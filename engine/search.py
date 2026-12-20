"""Boreas: bounded expectiminimax with iterative deepening.

Decision nodes alternate MAX (root player to act) and MIN (opponent). After each
action a chance node enumerates ``weather_outcomes`` from the core (only at
round boundaries; otherwise a single deterministic successor). Depth counts
player actions; chance nodes do not consume depth. Every transition goes through
the authoritative core (``apply_trusted_action`` for generated actions, then
``advance_turn``, which runs all automatic phases and terminal evaluation).

Alpha-beta pruning is used at decision nodes. Windows pass through
deterministic successors; real chance nodes search each outcome with a full
window, so their expected values are exact.

Selective expansion (``SearchConfig.selective``) ranks actions with cheap
heuristics and keeps the best few; it changes search only, never game rules, and
forfeits optimality guarantees. When in check every legal action is kept.

Weather models: ``stochastic`` enumerates every outcome at every round boundary;
``persist`` assumes the current hypothetical weather continues; ``hybrid``
enumerates outcomes at the first ``weather_horizon`` round boundaries along each
path and persists the then-current hypothetical weather after that. Boundaries
are counted per path, so the horizon is consistent across branches and
iterations. Real games always sample the true weather distribution.

Milestone 6 options (all off in ``engine.presets.BASELINE``): ``ordering =
"tactical"``, bounded capture ``quiescence`` at the horizon, and
``stop_on_forced = False``, which keeps deepening after an apparently forced
result because selective search does not prove it.

Milestone 7 option: ``fuel_aware`` tactical ordering ranks quiet moves lower by
their coal cost, more so when coal is short of the king's heating reserve.
Captures, promotions, checks, rescues and every check evasion are still kept.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace

from core.board import PieceType, Resource, file_of, rank_of
from core.economy import movement_cost
from core.config import Weather
from core.movement import may_reach, attack_map, piece_attacks
from core.rules import (
    advance_turn,
    apply_trusted_action,
    find_king,
    is_in_check,
    legal_actions,
    weather_outcomes,
)
from core.state import Action, BuildFactory, GameState, Manufacture, Move, Research
from core.technology import king_upkeep
from engine.evaluation import (
    DEFAULT_WEIGHTS,
    PIECE_VALUES,
    EvalWeights,
    attack_info,
    evaluate,
    exposure,
    technology_value,
)

WEATHER_MODELS = ("stochastic", "persist", "hybrid")
ORDERINGS = ("basic", "tactical")


@dataclass(frozen=True)
class SearchConfig:
    time_budget_s: float | None = 1.0  # wall clock, includes root preparation
    max_nodes: int | None = None  # fixed-work budget (reproducible); None = unlimited
    max_depth: int = 6
    selective: bool = True
    root_width: int = 12
    inner_width: int = 6
    build_sites: int = 2  # construction sites kept before width selection
    deploy_variants: int = 2  # deployment squares kept per site
    # "stochastic": enumerate authoritative weather outcomes.
    # "persist" (ablation): assume the current weather continues (always a
    # possible transition in the default table, so the core accepts it).
    weather_model: str = "stochastic"
    weights: EvalWeights = field(default_factory=lambda: DEFAULT_WEIGHTS)
    weather_horizon: int = 1  # hybrid only: round boundaries enumerated per path
    ordering: str = "basic"
    tactical_extra: int = 4  # tactical ordering: forcing actions kept beyond the width
    economic_slots: int = 3  # tactical ordering: most builds, orders and research kept per node
    quiescence: int = 0  # capture plies searched past the horizon (0 = off)
    quiescence_width: int = 4
    stop_on_forced: bool = True  # baseline: stop deepening once |value| >= win / 2
    fuel_aware: bool = False  # tactical ordering: quiet moves ranked lower by coal cost

    def __post_init__(self) -> None:
        if self.weather_model not in WEATHER_MODELS:
            raise ValueError(f"weather_model must be one of {WEATHER_MODELS}")
        if self.ordering not in ORDERINGS:
            raise ValueError(f"ordering must be one of {ORDERINGS}")
        if (self.weather_horizon < 0 or self.quiescence < 0 or self.quiescence_width < 1 or self.tactical_extra < 0
                or self.economic_slots < 0):
            raise ValueError("horizon, quiescence and extra widths must be non-negative")
        if self.max_depth < 1 or self.root_width < 1 or self.inner_width < 1:
            raise ValueError("depth and widths must be positive")
        if self.build_sites < 0 or self.deploy_variants < 1:
            raise ValueError("invalid build selection limits")


@dataclass
class SearchResult:
    action: Action
    value: float | None  # root player's perspective; None if no iteration completed
    completed_depth: int
    nodes: int  # decision nodes visited
    evaluations: int  # heuristic leaf evaluations
    chance_outcomes: int  # weather outcomes expanded at real chance nodes
    elapsed_s: float
    timed_out: bool
    fallback: bool  # True if no iteration completed and a cheap legal action was returned
    root_candidates: int
    legal_actions: int
    quiescence_nodes: int = 0


class _Timeout(Exception):
    pass


# --- cheap action ordering ---------------------------------------------------------------


def _order(state: GameState, actions: list[Action], config: SearchConfig, width: int, check) -> list[Action]:
    """Rank actions without transitions; optionally keep the best ``width``."""
    player = state.active
    theirs = attack_map(state, player.opponent)
    check()
    mine = attack_map(state, player)
    forward = player.forward
    coal = state.inventories[player.value][Resource.COAL.value]
    worst_upkeep = max(king_upkeep(state, player, w) for w in Weather)
    coal_scarce = coal < 3 * worst_upkeep
    deposits = [sq for sq, t in enumerate(state.board_map.tiles) if t.deposit is not None]
    enemy_king = find_king(state, player.opponent)

    def gives_direct_check(move: Move, kind: PieceType) -> bool:
        if not may_reach(move.to_sq, kind, enemy_king):
            return False
        return enemy_king in piece_attacks(apply_trusted_action(state, move), move.to_sq)

    def centrality(sq: int) -> float:
        return 3.5 - max(abs(file_of(sq) - 3.5), abs(rank_of(sq) - 3.5))

    def near_deposit(sq: int) -> bool:
        return any(max(abs(file_of(sq) - file_of(d)), abs(rank_of(sq) - rank_of(d))) <= 1 for d in deposits)

    scored: list[tuple[float, int, Action]] = []
    builds_by_site: dict[int, list[tuple[float, int, Action]]] = {}
    for index, action in enumerate(actions):
        if isinstance(action, Move):
            piece = state.board[action.from_sq]
            value = PIECE_VALUES[piece.kind]
            victim = state.board[action.to_sq]
            score = 0.0
            if victim is not None:
                score += 100 + 10 * PIECE_VALUES[victim.kind] - value
            if action.promotion is not None:
                score += 90 + PIECE_VALUES[action.promotion]
            if gives_direct_check(action, action.promotion or piece.kind):
                score += 50
            if theirs[action.to_sq] > 0 and piece.kind is not PieceType.KING:
                score -= 3 * value if mine[action.to_sq] == 0 else value
            if theirs[action.from_sq] > 0 and theirs[action.to_sq] == 0:
                score += 2 * value  # escape an attack
            if state.board_map.tile(action.to_sq).deposit is not None or near_deposit(action.to_sq):
                score += 1.5
            if piece.kind is PieceType.KING:
                score -= 2
            score += 0.5 * centrality(action.to_sq)
            scored.append((score, index, action))
        elif isinstance(action, Manufacture):
            score = 20 + 2 * PIECE_VALUES[action.kind] - (15 if coal_scarce else 0)
            scored.append((score, index, action))
        elif isinstance(action, Research):
            # Ranked with the economic actions: above quiet moves, below captures.
            score = 10 + 10 * technology_value(state, player, action.tech) - (10 if coal_scarce else 0)
            # Research changes attack geometry, so it can give check like a move.
            if is_in_check(apply_trusted_action(state, action), player.opponent):
                score += 50
            scored.append((score, index, action))
        elif isinstance(action, BuildFactory):
            site = action.square
            deploy = action.deploy_sq
            site_score = 15 + (mine[site] - theirs[site]) + (3 if near_deposit(site) else 0)
            site_score -= 10 if coal_scarce else 0
            deploy_score = (rank_of(deploy) - rank_of(site)) * forward + (2 if state.board[deploy] is None else -2)
            deploy_score += 0.5 * centrality(deploy) - (5 if theirs[deploy] > mine[deploy] else 0)
            builds_by_site.setdefault(site, []).append((site_score + 0.1 * deploy_score, index, action))
        else:
            raise TypeError(f"no ordering rule for action: {action!r}")
        check()

    if config.selective:
        sites = sorted(builds_by_site.values(), key=lambda v: max(v)[0], reverse=True)[: config.build_sites]
        for variants in sites:
            scored.extend(sorted(variants, key=lambda t: (-t[0], t[1]))[: config.deploy_variants])
    else:
        for variants in builds_by_site.values():
            scored.extend(variants)
    scored.sort(key=lambda t: (-t[0], t[1]))
    ordered = [a for _, _, a in scored]
    if config.selective and not is_in_check(state, player):
        ordered = ordered[:width]
    return ordered


def _order_tactical(state: GameState, actions: list[Action], config: SearchConfig, width: int, check) -> list[Action]:
    """Baseline ordering plus a cheap static exchange estimate.

    Captures that do not lose material, promotions, checks and rescues of pieces
    en prise are always kept (up to ``tactical_extra`` beyond the width), so
    selective search does not prune the forcing and defensive replies that
    decide tactics. Economic and research actions are ranked as in the baseline
    but fill at most ``economic_slots`` of the width: the baseline scores them
    above every quiet move, which left little room for piece moves.
    """
    player = state.active
    # Full baseline ranking (its build-site limits still apply), not yet truncated.
    base = _order(state, actions, config, len(actions), check)
    mine, _ = attack_info(state, player)
    theirs, least_theirs = attack_info(state, player.opponent)
    check()
    enemy_king = find_king(state, player.opponent)
    exposed = {
        sq for sq, p in state.pieces(player)
        if p.kind is not PieceType.KING and theirs[sq]
        and (mine[sq] == 0 or least_theirs[sq] < PIECE_VALUES[p.kind])
    }
    bonus: dict[int, float] = {}
    forcing: set[int] = set()
    coal = state.inventories[player.value][Resource.COAL.value]
    row = state.config.weather_transitions[state.weather]
    # Coal worth keeping for two worst-case heatings over the next weather row.
    reserve = 2 * max(king_upkeep(state, player, w) for w, p in row.items() if p > 0)
    for index, action in enumerate(base):
        if not isinstance(action, Move):
            continue
        piece = state.board[action.from_sq]
        value = PIECE_VALUES[piece.kind]
        victim = state.board[action.to_sq]
        pawn_push = piece.kind is PieceType.PAWN and victim is None
        defenders = mine[action.to_sq] - (0 if pawn_push else 1)
        unsafe = piece.kind is not PieceType.KING and theirs[action.to_sq] > 0 and (
            defenders <= 0 or least_theirs[action.to_sq] < value
        )
        score = 0.0
        if victim is not None:
            gain = PIECE_VALUES[victim.kind] - (value if unsafe else 0)
            score += 10 * gain
            if gain >= 0:
                forcing.add(index)
        elif unsafe:
            score -= 2 * value
        if action.promotion is not None:
            forcing.add(index)
        if action.from_sq in exposed and not unsafe:
            score += 3 * value
            forcing.add(index)
        elif config.fuel_aware and victim is None and action.promotion is None:
            fuel = movement_cost(state, action)[Resource.COAL.value]
            if fuel:
                score -= fuel * (0.5 if coal - fuel >= reserve else 3.0)
        if may_reach(action.to_sq, action.promotion or piece.kind, enemy_king) and enemy_king in piece_attacks(
            apply_trusted_action(state, action), action.to_sq
        ):
            forcing.add(index)
        bonus[index] = score
    check()
    # Baseline rank (earlier is better) shifted by the tactical bonus.
    ranked = sorted(range(len(base)), key=lambda i: 0.5 * i - bonus.get(i, 0.0))
    if not config.selective or is_in_check(state, player):
        return [base[i] for i in ranked]
    chosen: list[int] = []
    economic = 0
    for i in ranked:
        if isinstance(base[i], Move):
            chosen.append(i)
        elif economic < config.economic_slots:
            chosen.append(i)
            economic += 1
        if len(chosen) == width:
            break
    taken = set(chosen)
    extra = [i for i in ranked if i in forcing and i not in taken][: config.tactical_extra]
    return [base[i] for i in chosen + extra]


# --- search --------------------------------------------------------------------------------


class _Searcher:
    def __init__(self, root: GameState, config: SearchConfig, start: float):
        self.root_player = root.active
        self.config = config
        self.deadline = None if config.time_budget_s is None else start + config.time_budget_s
        self.nodes = 0
        self.evaluations = 0
        self.chance_outcomes = 0
        self.quiescence_nodes = 0
        self.order = _order_tactical if config.ordering == "tactical" else _order

    def check(self) -> None:
        if self.deadline is not None and time.perf_counter() >= self.deadline:
            raise _Timeout
        # Fixed work counts capture-extension nodes too (zero in the baseline).
        if self.config.max_nodes is not None and self.nodes + self.quiescence_nodes >= self.config.max_nodes:
            raise _Timeout

    def terminal_value(self, state: GameState, ply: int) -> float:
        value = evaluate(state, self.root_player, self.config.weights)
        # Prefer faster wins and slower losses.
        return value - ply if value > 0 else value + ply if value < 0 else value

    def candidates(self, state: GameState, width: int) -> list[Action]:
        actions = legal_actions(state)
        self.check()
        return self.order(state, actions, self.config, width, self.check)

    def outcomes(self, after: GameState, boundaries: int):
        """Weather successors of ``after``; ``boundaries`` counts earlier round boundaries on this path."""
        outcomes = weather_outcomes(after)
        if not outcomes:
            return [(None, 1.0)]
        model = self.config.weather_model
        if model == "persist" or (model == "hybrid" and boundaries >= self.config.weather_horizon):
            return [(after.weather, 1.0)]
        return outcomes

    def chance(self, after: GameState, depth: int, alpha: float, beta: float, ply: int, boundaries: int = 0) -> float:
        outcomes = self.outcomes(after, boundaries)
        if outcomes[0][0] is not None:
            boundaries += 1  # a round boundary, enumerated or not
        if len(outcomes) == 1:
            return self.decision(advance_turn(after, outcomes[0][0]), depth, alpha, beta, ply, boundaries)
        total = 0.0
        for weather, p in outcomes:
            self.check()
            self.chance_outcomes += 1
            # Full window: each outcome's value must be exact for the expectation.
            total += p * self.decision(advance_turn(after, weather), depth, -math.inf, math.inf, ply, boundaries)
        return total

    def quiesce(self, state: GameState, depth: int, alpha: float, beta: float, ply: int) -> float:
        """Bounded capture search past the horizon (fail-soft, persistent weather).

        Only captures of pieces en prise are tried, at most ``quiescence_width`` per
        node and ``depth`` plies deep. A side in check is not extended: the static
        value stands, so evasions are never pruned into an illegal shortcut.
        """
        self.check()
        self.quiescence_nodes += 1
        stand = evaluate(state, self.root_player, self.config.weights)
        mover = state.active
        maximizing = mover is self.root_player
        if depth == 0 or is_in_check(state, mover):
            return stand
        if maximizing:
            if stand >= beta:
                return stand
            alpha = max(alpha, stand)
        else:
            if stand <= alpha:
                return stand
            beta = min(beta, stand)
        theirs, least_theirs = attack_info(state, mover)  # the mover's attacks on enemy pieces
        guards, _ = attack_info(state, mover.opponent)
        targets = set()
        for sq, piece in state.pieces(mover.opponent):
            if piece.kind is not PieceType.KING and theirs[sq] and (
                guards[sq] == 0 or least_theirs[sq] < PIECE_VALUES[piece.kind]
            ):
                targets.add(sq)
        if not targets:
            return stand
        captures = [a for a in legal_actions(state) if isinstance(a, Move) and a.to_sq in targets]
        captures.sort(key=lambda m: (-PIECE_VALUES[state.board[m.to_sq].kind], PIECE_VALUES[state.board[m.from_sq].kind]))
        best = stand
        for move in captures[: self.config.quiescence_width]:
            after = apply_trusted_action(state, move)
            outcomes = weather_outcomes(after)
            nxt = advance_turn(after, after.weather if outcomes else None)
            value = (self.terminal_value(nxt, ply + 1) if nxt.result is not None
                     else self.quiesce(nxt, depth - 1, alpha, beta, ply + 1))
            if maximizing:
                best = max(best, value)
                alpha = max(alpha, best)
            else:
                best = min(best, value)
                beta = min(beta, best)
            if alpha >= beta:
                break
        return best

    def decision(self, state: GameState, depth: int, alpha: float, beta: float, ply: int, boundaries: int = 0) -> float:
        self.check()
        self.nodes += 1
        if state.result is not None:
            return self.terminal_value(state, ply)
        if depth == 0:
            self.evaluations += 1
            if self.config.quiescence:
                return self.quiesce(state, self.config.quiescence, alpha, beta, ply)
            return evaluate(state, self.root_player, self.config.weights)
        maximizing = state.active is self.root_player
        best = -math.inf if maximizing else math.inf
        for action in self.candidates(state, self.config.inner_width):
            value = self.chance(apply_trusted_action(state, action), depth - 1, alpha, beta, ply + 1, boundaries)
            if maximizing:
                best = max(best, value)
                alpha = max(alpha, best)
            else:
                best = min(best, value)
                beta = min(beta, best)
            if alpha >= beta:
                break
        return best

    def root(self, state: GameState, ordered: list[Action], depth: int) -> tuple[Action, float]:
        best_action, best_value = ordered[0], -math.inf
        alpha = -math.inf
        for action in ordered:
            value = self.chance(apply_trusted_action(state, action), depth - 1, alpha, math.inf, 1)
            if value > best_value:
                best_action, best_value = action, value
                alpha = max(alpha, value)
        return best_action, best_value


def search(state: GameState, config: SearchConfig = SearchConfig()) -> SearchResult:
    """Iterative-deepening expectiminimax from ``state.active``'s perspective."""
    start = time.perf_counter()
    if state.result is not None:
        raise ValueError("cannot search a terminal state")
    # Persisting weather (persist, hybrid beyond its horizon, quiescence) must be a
    # legal transition; configurations without self-transitions are rejected.
    persists = config.weather_model != "stochastic" or config.quiescence > 0
    if persists and any(row[w] <= 0 for w, row in state.config.weather_transitions.items()):
        raise ValueError("persisting weather needs nonzero self-transition probabilities")
    actions = legal_actions(state)  # nonempty for a nonterminal decision state
    searcher = _Searcher(state, config, start)
    fallback = actions[0]
    ordered = [fallback]
    best_action, best_value, completed, timed_out = fallback, None, 0, False
    try:
        ordered = searcher.order(state, actions, config, config.root_width, searcher.check)
        fallback = best_action = ordered[0]
        for depth in range(1, config.max_depth + 1):
            action, value = searcher.root(state, ordered, depth)
            best_action, best_value, completed = action, value, depth
            ordered = [action] + [a for a in ordered if a != action]  # principal move first
            if config.stop_on_forced and abs(value) >= config.weights.win / 2:
                break  # baseline: stop at an apparently forced result (not a proof)
    except _Timeout:
        timed_out = True
    return SearchResult(
        action=best_action,
        value=best_value,
        completed_depth=completed,
        nodes=searcher.nodes,
        evaluations=searcher.evaluations,
        chance_outcomes=searcher.chance_outcomes,
        elapsed_s=time.perf_counter() - start,
        timed_out=timed_out,
        fallback=completed == 0,
        root_candidates=len(ordered),
        legal_actions=len(actions),
        quiescence_nodes=searcher.quiescence_nodes,
    )

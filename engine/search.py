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
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from core.board import PieceType, Resource, file_of, rank_of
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
from engine.evaluation import DEFAULT_WEIGHTS, PIECE_VALUES, EvalWeights, evaluate, technology_value

WEATHER_MODELS = ("stochastic", "persist")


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

    def __post_init__(self) -> None:
        if self.weather_model not in WEATHER_MODELS:
            raise ValueError(f"weather_model must be one of {WEATHER_MODELS}")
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


# --- search --------------------------------------------------------------------------------


class _Searcher:
    def __init__(self, root: GameState, config: SearchConfig, start: float):
        self.root_player = root.active
        self.config = config
        self.deadline = None if config.time_budget_s is None else start + config.time_budget_s
        self.nodes = 0
        self.evaluations = 0
        self.chance_outcomes = 0

    def check(self) -> None:
        if self.deadline is not None and time.perf_counter() >= self.deadline:
            raise _Timeout
        if self.config.max_nodes is not None and self.nodes >= self.config.max_nodes:
            raise _Timeout

    def terminal_value(self, state: GameState, ply: int) -> float:
        value = evaluate(state, self.root_player, self.config.weights)
        # Prefer faster wins and slower losses.
        return value - ply if value > 0 else value + ply if value < 0 else value

    def candidates(self, state: GameState, width: int) -> list[Action]:
        actions = legal_actions(state)
        self.check()
        return _order(state, actions, self.config, width, self.check)

    def outcomes(self, after: GameState):
        outcomes = weather_outcomes(after)
        if not outcomes:
            return [(None, 1.0)]
        if self.config.weather_model == "persist":
            return [(after.weather, 1.0)]
        return outcomes

    def chance(self, after: GameState, depth: int, alpha: float, beta: float, ply: int) -> float:
        outcomes = self.outcomes(after)
        if len(outcomes) == 1:
            return self.decision(advance_turn(after, outcomes[0][0]), depth, alpha, beta, ply)
        total = 0.0
        for weather, p in outcomes:
            self.check()
            self.chance_outcomes += 1
            total += p * self.decision(advance_turn(after, weather), depth, -math.inf, math.inf, ply)
        return total

    def decision(self, state: GameState, depth: int, alpha: float, beta: float, ply: int) -> float:
        self.check()
        self.nodes += 1
        if state.result is not None:
            return self.terminal_value(state, ply)
        if depth == 0:
            self.evaluations += 1
            return evaluate(state, self.root_player, self.config.weights)
        maximizing = state.active is self.root_player
        best = -math.inf if maximizing else math.inf
        for action in self.candidates(state, self.config.inner_width):
            value = self.chance(apply_trusted_action(state, action), depth - 1, alpha, beta, ply + 1)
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
    if config.weather_model == "persist" and any(
        row[w] <= 0 for w, row in state.config.weather_transitions.items()
    ):
        raise ValueError("persist model needs nonzero self-transition probabilities")
    actions = legal_actions(state)  # nonempty for a nonterminal decision state
    searcher = _Searcher(state, config, start)
    fallback = actions[0]
    ordered = [fallback]
    best_action, best_value, completed, timed_out = fallback, None, 0, False
    try:
        ordered = _order(state, actions, config, config.root_width, searcher.check)
        fallback = best_action = ordered[0]
        for depth in range(1, config.max_depth + 1):
            action, value = searcher.root(state, ordered, depth)
            best_action, best_value, completed = action, value, depth
            ordered = [action] + [a for a in ordered if a != action]  # principal move first
            if abs(value) >= config.weights.win / 2:
                break  # forced result found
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
    )

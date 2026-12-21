# Frost & Foundry

*Forge your army. Weather the storm. Outthink your enemy.*

Frost & Foundry is a winter-themed strategy game combining chess tactics, industrial production, resource management and stochastic weather. Developed for AWS Winter Hacks, it aims to deliver a playable browser game against a custom computational opponent, provisionally named **Boreas**.

**Play it:** https://dq5zk8dlcb0yl.cloudfront.net. Play against Boreas, with two players on one device, online against a friend on another device, or watch two engines play.

**Demo video (under three minutes):** https://youtu.be/xXoObuQwQ2U

## Repository guide

| Path | Contents |
|---|---|
| [`core/`](core) | The authoritative game rules: board, state and actions, movement, economy, industry, technology, maps and turn transitions. No web, cloud or engine code. |
| [`engine/`](engine) | Boreas and the baseline agents: evaluation, random and greedy agents, expectiminimax search with weather chance nodes, difficulty presets. |
| [`api/`](api) | Game controller, JSON snapshots, FFN notation and game records, the local FastAPI server, and Engine lab data. |
| [`cloud/`](cloud) | The AWS deployment: Lambda handlers and game service, DynamoDB store, S3 archive, session codec, SAM and CloudFormation templates, build and deploy scripts. |
| [`frontend/`](frontend) | The React and TypeScript browser game (Vite). |
| [`tests/`](tests) | pytest suite for rules, engine, API, records and the cloud service. |
| [`benchmarks/`](benchmarks) | Reproducible experiments and their raw results; see [`benchmarks/README.md`](benchmarks/README.md). |
| [`docs/cloud/`](docs/cloud) | Cloud requirements, architecture, detailed design and capacity estimates. |

| Document | Purpose |
|---|---|
| `README.md` (this file) | Game rules, notation, architecture principles, how to run and deploy, hackathon context. |
| [`DEVELOPMENT.md`](DEVELOPMENT.md) | Implementation record: current status, decisions and their reasons, known limitations, test results, handoff notes. |
| [`EXPERIMENTS.md`](EXPERIMENTS.md) | Every experiment (E0–E15): question, method, seeds, results, interpretation and limitations. |
| [`docs/cloud/ARCHITECTURE.md`](docs/cloud/ARCHITECTURE.md) | The deployed AWS design on one page. |
| [`CLAUDE.md`](CLAUDE.md) | Working instructions for Claude Code, the AI coding agent used to build the project. |
| [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) | Provenance of every asset and the licences of third-party software. |
| [`RELEASE_AUDIT.md`](RELEASE_AUDIT.md) | Pre-submission audit covering security, licensing, documentation and release checks. |

Good places to start reading code: `core/rules.py` (the turn pipeline), `engine/search.py` (Boreas's search), `cloud/service.py` (the cloud game service) and `frontend/src/App.tsx` (the browser app). To run the game locally, see "Running the project".

## Computational challenge

Unlike conventional chess, players must jointly optimize tactical moves, territorial control, resource allocation and delayed industrial investments under uncertain environmental conditions. Weather changes can alter attack maps and king safety without a voluntary move. The engine must make strong decisions within a bounded computational budget.

The initial game is a two-player, alternating-action, perfect-information stochastic game. Future weather is unknown; its transition probabilities are public. No LLM is required for gameplay or search.

## Status and scope

This README began as the design specification. Everything described below is implemented and deployed at https://dq5zk8dlcb0yl.cloudfront.net unless marked deferred; `DEVELOPMENT.md` records the current status and known limitations. Numerical parameters are provisional and centralized in `core/config.py` for tuning.

**Required vertical slice:** custom chess rules, three resources, deposits and influence, factories and manufacturing, stochastic weather, king heating, a search-based opponent, browser UI and AWS deployment.

**After the vertical slice:** frozen water, a small technology tree, seeded procedural maps and agent benchmarking (at least a small benchmark is desirable for the submission).

**Deferred:** fog of war, individual piece heating, resource conversion, logistics networks, extensive research trees, distributed search and neural agents.

**Online duels (milestone 9A, deployed):** two people on separate devices can play through a private, single-use invitation link (no accounts, matchmaking, chat or clocks). Updates arrive by polling every few seconds, not instantly.

**Maps and technology tree (milestone 9B):** five premade deposit maps and a custom map editor (see "Maps" below), and a two-tier technology tree under ruleset `tech-tree-1`. Games stored under `winter-economy-1` keep their original five technologies and prices. Procedural maps, water and fog of war remain out of scope.

## Game rules

### Board and actions

- Standard 8 x 8 board and initial chess piece arrangement.
- White acts first. One voluntary action per player turn: move, build a factory, start manufacturing, or research (when enabled).
- Automatic income, upkeep, production and deployment do not consume the voluntary action.
- Kings cannot be captured. Voluntary actions must leave the acting player's king safe.
- Use standard pawn movement and promotion, including initial double moves only for original unmoved pawns on their starting rank. Manufactured pawns cannot deploy on either back rank and do not receive an initial double move. Castling and en passant are explicitly deferred for the hackathon; disclose these deviations in the UI. Promotion choices are queen, rook, bishop or knight.

### Resources and territory

Gold pays for construction and research; iron pays for manufacturing; coal moves pieces, powers factories and keeps the king alive. Represent inventories and costs using resource identifiers and quantities, not separate hard-coded transaction logic per resource. All transactions must preserve nonnegative balances.

A tile has terrain and an optional resource deposit. Pieces and infrastructure are independent board layers. Deposits are inexhaustible in the initial version.

### Maps

The host chooses the map before play; it never changes during a game and is stored with the session, record and archive. Deposits sit only on ranks 3–6, at most one per square; the starting pieces and terrain never change. Presets are rotationally symmetric (a square and its 180° image hold the same resource), which mirrors each side's access but does not by itself make a map fair.

| Map | Deposits (gold / iron / coal) | Idea |
| --- | --- | --- |
| The Foundry (default) | gold f4 c5; iron c3 f6; coal g3 b6 | The original map. |
| Frozen Frontier | gold b3 g6; iron g3 b6; coal d4 e5 | The only coal is central and contested. |
| Iron Basin | gold e3 d6; iron c3 f6 f3 c6 e4 d5; coal h4 a5 | Abundant iron, coal only on the edges. |
| The Goldfields | gold d4 e5 e4 d5; iron b3 g6; coal g3 b6 | Central gold. |
| No Man's Land | gold d4 e5; iron e4 d5; coal c4 f5 | Every deposit between the armies (ranks 4–5). |

Custom maps are built in the new-game screen (gold, iron, coal or erase brushes; mirroring on by default; reset and clear) and validated again by the server. Asymmetric and empty maps are allowed, with warnings.

Influence is the number of friendly pieces geometrically attacking a square, including defended friendly-occupied squares and pinned pieces. Pawn attacks differ from pawn movement. Sliding attacks stop at the first occupied square or impassable terrain. Count each attacking piece once, even if multiple movement patterns reach the same square. Factories do not block rays. Control requires strictly greater influence than the opponent; ties yield no deposit income.

At the beginning of a player's turn, collect fixed passive income and the yield of each controlled deposit. Captures grant gold. No income is proportional to army size.

| Resource | Initial stock | Passive income per turn | Yield per controlled deposit |
| --- | ---: | ---: | ---: |
| Gold | 50 | 5 | 3 |
| Iron | 30 | 2 | 3 |
| Coal | 25 | 1 | 4 |

Capture rewards: pawn 1, knight/bishop 3, rook 5, queen 9 gold. The king is never captured.

The default map, The Foundry, has coal at b6/g3, iron at f6/c3 and gold at c5/f4 (other maps: see "Maps"). All other tiles are land. No deposits on starting ranks. *Design note, not implemented:* a later version could generate maps from a seed using rotationally paired placements in ranks 3–6, rejecting overlaps and disconnected land layouts. Rotational terrain symmetry does not guarantee equal chess positions. Water is optional and disabled initially.

### Industry

Build a factory for 25 gold on an empty land square with superior friendly influence and no existing infrastructure. Each player may own at most two existing factories at a time (configurable; destroyed factories free capacity). Choose one adjacent deployment square (including diagonals) when building. It must be on the board and land in the initial rules; it may become occupied later. Factories may coexist with pieces after construction and do not block movement. An enemy piece landing on a factory destroys it and its production order without a refund. Friendly pieces can defend factories by occupying them.

Each factory has one production slot. Starting an order consumes a voluntary action and pays iron immediately. A factory may not start another order until the previous piece has deployed. No king production.

| Piece | Iron cost | Owner-turn production ticks |
| --- | ---: | ---: |
| Pawn | 5 | 1 |
| Knight | 15 | 2 |
| Bishop | 15 | 2 |
| Rook | 25 | 3 |
| Queen | 45 | 5 |

Production first advances at the owner's next automatic phase. Active orders consume coal per tick. Insufficient coal pauses production. Completed pieces deploy automatically onto the designated square if empty, traversable, free of enemy infrastructure, and valid for the piece type; otherwise they wait without additional production upkeep. Do not permit pawn orders at factories whose deployment square is a back rank. Process factories in stable board-coordinate order to resolve coal scarcity and deployment conflicts reproducibly.

### Winter

Weather states: Clear, Snowfall, Blizzard. A freeze is a transition toward colder weather; a thaw is a transition toward warmer weather. Neither is a separate state. Start Clear; sample weather once at the beginning of each new round after both players have acted, not before the first turn.

| Current / next | Clear | Snowfall | Blizzard |
| --- | ---: | ---: | ---: |
| Clear | .75 | .25 | 0 |
| Snowfall | .20 | .55 | .25 |
| Blizzard | 0 | .35 | .65 |

| Effect | Clear | Snowfall | Blizzard |
| --- | ---: | ---: | ---: |
| Maximum sliding range | 7 | 4 | 2 |
| King coal upkeep (heating) | 2 | 3 | 4 |
| Active factory coal upkeep | 1 | 2 | 3 |

Pawns, knights and kings retain their normal movement. Sliding range affects attacks as well as movement. Passive coal income is deliberately below every king upkeep, so a player must hold coal deposits or draw down reserves.

**Moving burns coal** (milestone 7, ruleset `winter-economy-1`). A piece move costs coal by the moving piece's type and the current weather, whatever the distance. Captures, promotions and technology-granted steps cost the same; a promoting pawn pays the pawn cost. Deployment and the king are free.

| Piece | Clear | Snowfall | Blizzard |
| --- | ---: | ---: | ---: |
| Pawn | 0 | 1 | 1 |
| Knight, bishop | 1 | 1 | 2 |
| Rook | 1 | 2 | 3 |
| Queen | 2 | 3 | 4 |
| King | 0 | 0 | 0 |

A move its owner cannot pay for is not legal. **Attacks ignore coal**: an unfuelled piece still attacks, gives check, defends and counts for influence, so attack maps, deposit control and check detection never depend on inventories. A check must be answered by a move that is both affordable and king-safe; with none, it is checkmate. There is no pass and no emergency coal market, so a player whose only legal moves are unaffordable is stalemated (or mated).

**King cold exposure.** Each king has an exposure level, starting at 0 (Warm). At the owner's turn start, after income, the king is heated: if the player can pay the full upkeep, they pay and exposure falls by 1 (to at least 0); otherwise nothing is paid and exposure rises by 1. Levels are Warm, Cold, Critical and, at the threshold of 3, Frozen: the game ends at once and that player loses. On an unpaid heating turn the player's unfinished factory orders do not advance (their coal is kept for the king); completed pieces still deploy. The threshold lives in `GameConfig.exposure_threshold`; `LEGACY_CONFIG` reproduces the earlier rules (threshold 1, free movement, 30 starting and 2 passive coal, upkeep 1/2/3). The values above were chosen by experiment E11 (`EXPERIMENTS.md`).

Optional water: impassable in Clear and Snowfall, traversable in Blizzard. Sliding rays cannot cross unfrozen water; knights can jump over it but cannot land there. A non-king stranded by a thaw cannot move or attack until refrozen. To avoid unresolved king-stranding semantics, kings may not enter water tiles in this initial extension. This is a provisional simplification, not a required feature.

### Technology

Research is a voluntary action paid in gold. A technology is player-wide and permanent, applies to pieces built later too, and can be researched only once. Research must leave the researcher's king safe, so it is unavailable while in check. It can give check: a newly gained step may attack the enemy king. Costs are provisional and live in `GameConfig.research_cost`, prerequisites in `GameConfig.research_prerequisites`; an empty mapping disables research.

Ruleset `tech-tree-1` (current) has six upgrade lines with two tiers. A tier II technology requires its tier I and **replaces** its magnitude rather than adding a second full bonus. Ruleset `winter-economy-1` (games stored before milestone 9B) offers only the five tier I technologies without Fuel Efficiency.

| Technology | Token | Requires | Cost | Effect |
| --- | --- | --- | ---: | --- |
| Mechanized Rooks I | MR | – | 40 gold | Rooks may also move or capture one square diagonally. |
| Mechanized Rooks II | MR2 | MR | 65 gold | Diagonal reach up to two squares; a piece on the first square blocks the second. |
| Mobile Cavalry I | MC | – | 35 gold | Knights may also move or capture one square orthogonally. |
| Mobile Cavalry II | MC2 | MC | 60 gold | Orthogonal reach up to two squares without jumping; L-moves still jump. |
| Winter Logistics I | WL | – | 45 gold | Sliding range +1 in Snowfall and Blizzard, never above the Clear range. |
| Winter Logistics II | WL2 | WL | 70 gold | Sliding range +2 instead, never above the Clear range. |
| Efficient Furnaces I | EF | – | 30 gold | Each production turn burns 1 coal less, never below 1. |
| Efficient Furnaces II | EF2 | EF | 50 gold | 2 coal less instead, never below 1. |
| Royal Insulation I | RI | – | 40 gold | King heating costs 1 coal less, never below 1. |
| Royal Insulation II | RI2 | RI | 65 gold | 2 coal less instead, never below 1. |
| Fuel Efficiency I | FE | – | 45 gold | A move whose table cost is 2 or more costs 1 coal less. |
| Fuel Efficiency II | FE2 | FE | 70 gold | 2 coal less instead, never below 1. Moves costing 0 or 1 are unchanged. |

The tier II rook and knight patterns are fixed at two squares in every weather: weather and Winter Logistics never lengthen or shorten them. Like all movement, they ignore fuel when attacking: an unaffordable piece still attacks, defends and gives check. Fuel Efficiency is applied inside the authoritative `movement_cost(state, move)`, using the weather and piece table cost as its basis, so cheap pawn and king moves stay as they are and no costly piece becomes free.

The new patterns also count as attacks. They affect check, influence over deposits and squares, and where factories may be built. Technology is a small fixed set of rule modifiers, not a generic effect framework.

### Turn lifecycle and terminal states

A decision state is a state after all automatic turn-start operations. The initial game enters White's automatic phase before the first decision.

1. At a new round boundary, apply the explicitly supplied weather outcome.
2. Compute influence and collect the active player's income.
3. Heat the king: pay its upkeep and warm it one level, or pay nothing and chill it one level. Terminate immediately if it reaches the freezing threshold.
4. Advance the active player's factories (only if the king was heated) and deploy completed pieces in stable order.
5. Recompute attacks and determine legal actions.
6. If there are no legal actions, checkmate if the active king is attacked, otherwise stalemate. If the round limit has been reached, draw unless a higher-priority terminal condition applies.
7. Select and apply exactly one legal voluntary action; it must leave the acting king safe, and a piece move must be paid for in coal.
8. Switch active player, increment the completed-round count after Black, and enter the next automatic phase.

Automatic events may put either or both kings in check. Only the active player's king must be safe after that player's voluntary action. Never reject a weather outcome because of check. Do not declare checkmate immediately after an opponent's action: automatic deployment or weather may resolve it. Kings cannot be captured, and king adjacency remains prohibited in voluntary moves. Evaluate terminal states before exposing a decision to an agent. Resignation is supported at the game-controller level. Use a configurable 100-completed-round draw limit initially. Conventional insufficient-material, fifty-move and repetition rules are deferred because resources and production alter their meaning.

## Game notation and records

Games are recorded in **Frost & Foundry Notation, version FFN-3**. Every token is derived on the server from the authoritative transition, never re-derived by the browser:
- the state before the action, which is used for SAN disambiguation
- the state after it
- the weather that was actually drawn
- the next decision state

FFN-2 added a research token; FFN-3 adds cold-exposure events (movement fuel is recorded in the JSON record, not the text). It keeps SAN where the rules agree with chess. It is **not** SAN-compatible: there is no castling or en passant, and check markers are evaluated differently (see below).

| Voluntary action | Token | Notes |
| --- | --- | --- |
| Move | `e4`, `Nbd2`, `R1a3`, `Qa1b2`, `exd5`, `e8=Q` | SAN piece letters, `x` for captures, file/rank/square disambiguation, `=` promotion |
| Build a factory | `F@e3>d4` | factory on e3, pieces deploy to d4 |
| Order a piece | `F@e3:N` | knight ordered at the factory on e3 |
| Research | `T:MR` | the technology's token from the table under "Technology": `MR`, `MC`, `WL`, `EF`, `RI`, `FE`, or a tier II token such as `MR2` |

**Check markers.** `+` or `#` is appended to the action token and evaluated once, at the **next decision point**: after the action, any weather change and the opponent's turn-start phase.
- It means the player who must decide next is in check (`+`) or checkmated (`#`).
- A move that attacks the king carries no `+` if a weather change shortens the attacker's range first.
- A quiet move carries `+` if a deployment, or an earlier automatic event, leaves the opponent in check at their decision.
- A frozen king gets no marker; its event and the result say what happened.

**Automatic events** follow the action in square brackets, in the order they happened, so they are never mistaken for choices:

| Event | Token |
| --- | --- |
| Factory destroyed by the action | `[xF@e3]` |
| Weather changed at the round boundary (unchanged weather is omitted from the text) | `[~Snowfall]` |
| Manufactured piece deployed at its owner's turn start | `[N@d4]` |
| Production paused for lack of coal | `[F@e3 paused]` |
| Finished piece waiting because its deployment square is occupied | `[F@e3 blocked]` |
| King went unheated and got colder | `[K@e1 cold]`, `[K@e1 critical]` |
| King heated again and warmed one level | `[K@e1 warming]`, `[K@e1 warm]` |
| King reached the freezing threshold; its owner loses | `[K@e1 frozen]` |

**Results** use `1-0`, `0-1`, `1/2-1/2` or `*` (in progress), followed by the reason in braces, for example `0-1 {White's king froze}`. Other reasons are checkmate, stalemate, round limit and resignation. The text record has one round per line:

```
[Event "Frost & Foundry"]
[Notation "FFN-3"]
[White "Human"]
[Black "Boreas Commander"]
[Position "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"]
[Map "The Foundry"]
[Deposits "c3:iron g3:coal f4:gold c5:gold b6:coal f6:iron"]
[Seed "hidden until the game ends"]
...
1. F@e3>e4 e5 [~Snowfall]
2. F@e3:N F@e7>d6 [~Blizzard]
3. d4 F@e7:Q [~Snowfall] [N@e4]
*
```

**The JSON record** (`frost-and-foundry/game-record`, version 3) holds enough structured data for a future replay:
- game id, mode, and each player: a human, or an engine preset with its settings
- the full rule configuration and a short `sha256` fingerprint of it
- the starting position, deposit map, inventories and technologies
- every ply: structured action, description, notation, check flags, events with their phase (including coal burned by the move and changes in cold exposure), and Boreas's search statistics for its own moves
- the realized weather of each round, the final position, inventories and exposure, and the result

The weather seed fixes every future weather draw, so it appears only once the game has ended. The weather RNG state never appears at all. In the browser, the game record panel can copy the text record or download it as text or JSON. The same records are served at `GET /api/games/{id}/record.txt` and `GET /api/games/{id}/record`.

## Architecture

Use Python initially for rapid implementation, pytest for tests, a lightweight HTTP API and React/TypeScript frontend (or a simpler browser UI if necessary). Keep the core independent of web frameworks, AWS, UI and search. Prefer a modular monolith, plain dataclasses, enums, functions and small modules. Avoid speculative interfaces, inheritance hierarchies, event buses and microservices.

### State and transition contracts

The state must contain all information required for future transitions: board pieces and relevant movement flags, static map, both inventories, factories and production orders, unlocked technologies, weather, active player, completed rounds and terminal result. Rules/configuration and map data may be shared if immutable. No mutable aliases between independent search branches.

Suggested conceptual interfaces (names may be adapted):

```python
initial_state(config, board_map) -> GameState
attack_map(state, player) -> AttackMap
is_in_check(state, player) -> bool
legal_actions(state) -> list[Action]
apply_action(state, action) -> GameState
weather_outcomes(state) -> list[tuple[Weather, float]]
advance_turn(state, weather_outcome) -> GameState
```

`apply_action` performs only the voluntary action, not income, weather or production. `advance_turn` switches players and performs the next automatic phase; it accepts an explicit outcome at round boundaries and no outcome otherwise. Keep intermediate states internal to the transition pipeline; public agent-facing states are decision or terminal states. Legality checks simulate only the voluntary action, not future weather or upkeep. An internal unchecked action application may be used to avoid recursive validation. Public action submission validates legality. Never generate actions that capture a king.

The controller samples real weather using a seeded RNG external to the core; search enumerates or samples hypothetical outcomes from the same distribution. No hidden random calls in the transition engine. Expose a player observation function at the API boundary when needed; initially all gameplay state is public, but RNG internals and future outcomes are not. Do not implement hidden-information search now.

Movement generation should compose base movement patterns with enabled modifiers, apply terrain/weather/occupancy rules, then filter candidate actions for king safety. Share attack semantics across legality, influence and evaluation, while keeping pawn movement distinct from attacks. Do not depend on a standard chess library's legal-move generator where its assumptions conflict with the variant.

### Repository layout

The implemented layout is described under "Repository guide" at the top. It follows the original plan, except that the AWS deployment lives in `cloud/` (instead of `infrastructure/`) and its design documents in `docs/cloud/`. Modules exist only where they have real responsibilities.

## Boreas engine

Implement a random legal-action agent and a greedy evaluation agent first. Then implement bounded stochastic adversarial search: shallow expectiminimax is the initial candidate, with explicit chance outcomes at round boundaries. Use a node or time budget and always retain a legal fallback. Evaluate terminal states before heuristic evaluation. Score from a consistent player perspective; maximize for that player and minimize for the opponent. Include material, king safety, resources, production capacity, pending reinforcements and winter resilience. Keep weights configurable. Measure branching factor and throughput before adding MCTS, caching or progressive widening. Do not claim optimal play.

Benchmark against the greedy baseline using paired seeds and swapped colours; report sample size, win/draw rates, decision latency and search budget. A weather-blind ablation is desirable if time permits. Do not invent benchmark results.

## Delivery plan

1. Basic game core: state, attack maps, movement, legal actions and terminal detection.
2. Economy, factory construction, production and deployment; integrate automatic phases and weather.
3. Baseline agents and bounded stochastic search; run complete seeded games.
4. Browser UI and API: human versus engine, legal action selection, resources, factories, weather probabilities and clear result display.
5. Deploy on AWS; prefer a minimal Lambda/API Gateway backend and static frontend hosting (Amplify or S3/CloudFront). Keep deployment credentials out of the repository. Add persistence only if required for a usable demo.
6. Benchmark, polish, document actual setup and limitations, record demo and submit. Protect submission time; cut optional features before cutting the playable loop.

## Correctness requirements

Test attack versus movement semantics, blocked rays, pins, king safety, promotion, influence ties, nonnegative resources, construction eligibility, production timing, blocked deployment, factory destruction, upkeep priority, deterministic weather transitions, simultaneous check, automatic check resolution, terminal precedence and branch isolation. Test a complete seeded agent-versus-agent match. Add optional-feature tests only when implementing those features.

## Running the project

Milestones 1–9B are implemented:

- **Rules core** in `core/`: chess without castling or en passant, economy and territorial income, factories with a two-factory cap, manufacturing, weather, king heating and the automatic turn phase.
- **Boreas engine** in `engine/`: evaluation, random and greedy baselines, and bounded expectiminimax with weather chance nodes.
  - The improved engine (milestone 6) adds threat and coal-runway evaluation and tactical move ordering. It beat the previous engine in held-out matches (see `EXPERIMENTS.md`, E8).
  - Weather models: `stochastic` (every outcome at every round boundary), `persist`, and `hybrid` (outcomes for the first H weather changes on each line, then persistence).
- **Four difficulties:** Recruit, Commander (default), General and Marshal think for about 0.5, 1, 2 and 3 seconds per move. All four use the improved engine. During its lookahead it assumes the current weather holds, which measured stronger than enumerating every weather outcome in the same time (`EXPERIMENTS.md`, E9). The weather-enumerating and hybrid models remain available for experiments.
- **FastAPI game service** in `api/`.
- **React browser game** in `frontend/`: a winter-industrial interface with riveted SVG pieces, factory smoke, animated snowfall, blizzard frost and freeze and thaw transitions. The weather effects are cosmetic and respect reduced-motion settings.
- **Game notation and records:** FFN-3 notation and text and JSON exports, described under "Game notation and records".
- **Technology tree:** six upgrade lines with two tiers each (see "Technology"), shown as a clickable prerequisite graph in the Research tab.
- **Maps:** five premade deposit maps and a custom map editor (see "Maps").
- **Four ways to play:**
  - against Boreas (the default)
  - two people taking turns on one device
  - online against a friend on another device, through a private invitation link (cloud deployment only)
  - watching two engines play, with play, pause, single-step and a pace control
- **Usability:**
  - full-window layout with independently scrolling panels, a square board that scales, and an optional full-screen mode
  - last-move and check highlights, and a board flip
  - captured pieces and material balance, resource changes per turn and action, and factory status
  - coal warnings, explanations for unavailable actions, and tooltips
  - a dismissible quick-start guide
- **Sound:** synthesized in the browser with Web Audio. Cues play only for actions that actually happened. Optional wind follows the weather. Mute and volume settings are remembered.
- **Engine laboratory:** a tab with charts and tables of the measured experiments. Every figure is read live from `benchmarks/results/`, and each section links its raw files.

- **AWS deployment** (milestone 8B/8C): the game is live at **https://dq5zk8dlcb0yl.cloudfront.net**, in ap-south-1 (Mumbai). It uses CloudFront, a private S3 site bucket, an API Gateway HTTP API, three workload Lambda functions (gameplay, versus AI, spectator AI), DynamoDB for durable sessions and history, and a private S3 archive of finished games. Games survive refreshes and redeployments. Each game has a secret session key, and engine searches pass through bounded admission pools. Design: [`docs/cloud/ARCHITECTURE.md`](docs/cloud/ARCHITECTURE.md) and [`docs/cloud/DESIGN.md`](docs/cloud/DESIGN.md).
- **Workload isolation** (milestone 10B, 2026-12-21): after AWS raised the account's Lambda concurrency quota from 10 to 1,000, each function got its own reserved concurrency: gameplay 20, versus AI 8, spectator AI 3, sweep 2, with 967 left unreserved. One workload can no longer use up another's executions. Search capacity is unchanged at 2 versus and 1 spectator searches, and E16 measured no speedup, as expected. Evidence: `EXPERIMENTS.md` E16.

Optional features (water, procedural maps) are not implemented. Experimental results are recorded in `EXPERIMENTS.md` and `benchmarks/results/`.

Verified setup and tests (Python 3.11+, Node 20+):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python -m pytest
```

Play in the browser (production build, one server, same origin):

```bash
cd frontend && npm install && npm run build && cd ..
.venv/bin/uvicorn api.app:app --port 8000
# open http://127.0.0.1:8000/
```

Frontend development with hot reload: run the uvicorn command above, then `cd frontend && npm run dev` and open http://localhost:5173/; Vite proxies `/api` to port 8000. The local server keeps games in memory, so they are lost when it restarts; the cloud deployment stores them in DynamoDB.

Deploy to AWS (needs the AWS CLI with credentials for the account, SAM CLI and Python 3.12; no Docker):

```bash
cloud/deploy.sh all        # backend stack, then the CloudFront stack, then the site
cloud/deploy.sh backend    # code or configuration changes only
cloud/deploy.sh site       # frontend changes only
BUDGET_EMAIL=you@example.com cloud/deploy.sh backend   # monthly budget alerts (optional)
EXTRA_PARAMS="InteractiveSlots=1 SpectatorSlots=0" cloud/deploy.sh backend   # throttle engine spend
```

Operations, spend monitoring and teardown that keeps the archives: [`docs/cloud/DESIGN.md`](docs/cloud/DESIGN.md) §8.

Verified benchmark commands:

```bash
# Paired trajectory runs with per-decision records. Engine names come from engine/presets.py:
# boreas (improved), boreas-base (frozen previous engine), boreas-persist, boreas-hybrid1, boreas-hybrid2, boreas-q.
.venv/bin/python -m benchmarks.trajectory boreas boreas-base --pairs 8 --seed 1000 --round-limit 60 --max-nodes 400
.venv/bin/python -m benchmarks.compare trajectory-<file>.json
.venv/bin/python -m benchmarks.trajectory greedy greedy --pairs 20 --variant passive-coal-1 --round-limit 60
.venv/bin/python -m benchmarks.analyze_trajectories trajectory-<file>.json
.venv/bin/python -m benchmarks.difficulty_depth
# Older harness; its "boreas" is the previous (baseline) engine.
.venv/bin/python -m benchmarks.match boreas greedy --pairs 2 --budget 0.5 --round-limit 60
.venv/bin/python -m benchmarks.search_budget
.venv/bin/python -m benchmarks.transitions --label current
.venv/bin/python -m benchmarks.factory_cap --seeds 20 --round-limit 60
```

Add further verified commands as milestones are completed. Do not publish placeholder commands as working instructions.

## AI tools used

Frost & Foundry was built during AWS Winter Hacks 2026 with substantial AI assistance:

- **ChatGPT** (OpenAI): brainstorming, drafting each milestone's instructions for the coding agent, and reviewing reported progress.
- **Claude Code** (Anthropic), running Claude Opus 5.5: detailed system design, most of the source code, tests, experiments, documentation, and AWS deployment and verification. It used browser-automation (Playwright), AWS and GitHub tools. `CLAUDE.md` holds its working instructions, and its commits carry a `Co-Authored-By: Claude` line.

The project owner formulated the problem, designed the game and its requirements, made the architectural and product decisions, directed the experiments and playtested the game. Much of the code was written by Claude Code rather than by hand; the owner reviewed and directed it. No other AI tools were used.

## Licence and credits

Third-party software and asset provenance: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Copyright © 2026 Anjana Parepalli. All rights reserved. The project deliberately has no open-source licence: others may view the code and fork it on GitHub (as GitHub's terms allow), but may not reuse, modify or redistribute it without permission.

## Hackathon context

Frost & Foundry is a submission to **AWS Winter Hacks** (WeMakeDevs × AWS Builder Center). Everything below was taken from https://www.wemakedevs.org/aws/winter and its rules page on 2026-12-19. The official pages take precedence; check them again before submitting.

### Mandatory requirements

- **Deadline:** the event runs Dec 17–20, 2026, and submissions close at **midnight IST, Sunday Dec 20**.
- **Who can enter:** university students in India aged 18 or over, in teams of 1–4.
  - Each member registers with their own account.
  - Student verification is mandatory, before or after submitting.
- **Deliverables**, submitted once per team on the hackathon's submission form:
  - a **public repository**
  - a **demo video under three minutes** on YouTube, public or unlisted, that opens in a signed-out browser
  - a **short writeup** covering the problem, the build and where AWS fits
- **AWS:** the project must use AWS (open-source tools, cloud services, or both), and **the demo video must show it**. Naming AWS in the writeup alone is not enough.
- **Originality:** the project must be started during the event, and the repository history must match the event dates.
  - Open-source libraries and templates are allowed. Anything we did not write needs a credit and a licence that allows its use.
- **AI tools:** allowed, but they must be **listed in the writeup**.
- **Judging:** judges score only what is submitted. There is no live demo.

### Judging criteria (no weights published)

1. Idea and impact.
2. Built on AWS. Using AWS is mandatory to win a prize.
3. Design and usability.
4. The execution.
5. The demo video.

- **Theme:** winter and the festive season, making winter easier for someone or bringing festive cheer.
- **Prizes:** AWS credits for the top 8. Top students get fast-track Amazon interviews, considered separately from prizes.
- **AWS free tier:** deploying on free-tier services counts in full. New accounts get up to $200 in credits.

### Our submission strategy

Frost & Foundry is not merely a winter-themed chess game. It is an original strategy game built around a difficult underlying computational problem: resource-constrained stochastic adversarial planning.

Its technical contributions include:

- An authoritative simulation combining chess, industrial production, territorial resource collection and stochastic weather.
- Boreas, a time-budgeted, selective expectiminimax engine.
- Empirically motivated game design decisions addressing search-space explosion.
- Measured simulation and search performance improvements.
- Reproducible experimental infrastructure and baseline-agent comparisons.
- An interactive browser experience exposing the computational engine to players.

The development narrative and experimental evidence in DEVELOPMENT.md, EXPERIMENTS.md and benchmarks/results/ are important submission assets.

Preserve both positive and negative experimental findings. Do not exaggerate results or make unsupported claims about engine strength, gameplay balance or statistical significance.

### Remaining priorities

*Status 2026-12-20: features are frozen for submission; items 2–3 are done, and the pre-submission audit is in [`RELEASE_AUDIT.md`](RELEASE_AUDIT.md).* The priorities were:

1. Targeted improvements based on human playtesting.
2. Meaningful and reliable AWS deployment. **Deployed** (milestone 8B/8C): see [`docs/cloud/ARCHITECTURE.md`](docs/cloud/ARCHITECTURE.md). Requirements and measured capacity: [`docs/cloud/REQUIREMENTS.md`](docs/cloud/REQUIREMENTS.md) and [`docs/cloud/CAPACITY.md`](docs/cloud/CAPACITY.md).
3. End-to-end verification of the deployed application.
4. Clear presentation of the computational problem and our technical contributions.
5. Submission documentation and demonstration video.
6. Additional gameplay features only if the essential deliverables are secure.

Prioritize complete, demonstrable functionality over unfinished feature breadth.

Continue to maintain extensibility without overengineering. Avoid unnecessary infrastructure, speculative abstractions and additional research that could jeopardize submission readiness.

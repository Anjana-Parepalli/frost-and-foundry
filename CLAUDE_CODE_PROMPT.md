# Claude Code — Frost & Foundry, milestone 1

Read README.md in the repository root. It is the authoritative project specification. We are building for AWS Winter Hacks with very limited time remaining. Your task in this invocation is **only milestone 1: the basic game core**, not the entire project.

Inspect the repository and existing files first. Preserve useful existing work. If it is empty, create only the minimal Python package structure, test configuration and files required for this milestone. Use Python 3.11+ and pytest. Do not install unnecessary dependencies or introduce frameworks.

## Engineering constraints

- Extensible foundations, minimal implementation. Use simple typed dataclasses, enums and functions. No generic plugin system, ECS, event bus, abstract factories, speculative inheritance or empty future modules.
- One authoritative simulation shared eventually by gameplay, AI and benchmarks. No UI, AWS, network or LLM dependencies in the core.
- Model terrain, deposits, pieces and infrastructure as independent concepts. Establish resource identifiers and a compact inventory representation if needed for the state contract; do not implement economic behavior yet. Do not implement unused placeholder systems just to mirror the README layout.
- Keep state transitions deterministic and independent of RNG. Ensure sibling simulated states cannot mutate each other. Prefer simple copying initially; optimize only after profiling.
- Separate geometric attacks from pseudo-legal movement and legal actions. Design movement generation so weather range limits and additional movement patterns can be added locally, without rewriting king safety logic. Do not build a generic rule DSL.
- Do not use conventional chess legality routines that assume the variant is ordinary chess.

## Implement now

1. Board coordinates, players, piece types, pieces, board/map representation, minimal game state and move action. Initialize the standard chess position and fixed deposit map from README.md. Weather can initially be Clear only in behavior; represent the three states if useful. Use a consistent coordinate convention and document it.
2. Geometric attacks and influence counts, including pawn diagonals, friendly defended squares, pinned pieces, and ray blocking. Deduplicate a piece's contribution to each square.
3. Pseudo-legal moves for all six piece types, captures, original pawn double steps and promotion. No castling or en passant in this milestone. Never permit king capture.
4. King safety and legal move filtering via simulation of the voluntary action. Handle a state where both kings are attacked: only the acting king must be safe after its action. Keep voluntary action application separate from turn advancement.
5. Basic alternating-turn driver for testing and checkmate/stalemate detection at the decision boundary. Do not hardwire terminal detection into voluntary action application; later automatic phases must be able to change the board before terminal evaluation. Do not implement income, factory logic, weather sampling or research in this invocation.
6. Focused pytest tests and a minimal executable smoke test (a short sequence of legal moves is enough). Include the initial 20 legal moves, blocked rays, pawn attacks versus movement, friendly defended squares, pinned pieces, check evasion, promotion, checkmate, stalemate, forbidden king capture, simultaneous-check handling and state isolation. Run the tests and fix failures.

## Workflow and stopping condition

Work directly on files. Make a brief plan (at most six lines), then implement and test without waiting for approval unless a genuinely blocking ambiguity exists. Use the README's rules; choose simple local defaults for minor implementation details and report them. Do not silently change game rules. Avoid repeatedly reading the entire repository or printing long file contents. Do not generate extensive design documents, frontend scaffolding, AWS configuration or search code yet.

Stop when milestone 1 is working and tests pass, or report a concrete blocker. Update README only with verified run/test commands and actual milestone status; preserve the design specification. Do not commit or push unless explicitly asked.

Return a concise handoff: files changed, implemented behavior, test command and actual result, any deviations or unresolved issues, and the next smallest implementation step (economy and industry). Do not claim tests passed unless executed successfully.

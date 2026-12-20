# Frost & Foundry — Development Instructions

## Sources of Truth

- `README.md` defines the project requirements, game mechanics, architectural principles and scope.
- `CLAUDE_CODE_PROMPT.md` (a local, untracked file) defines the current implementation task.
- `DEVELOPMENT.md` records implementation progress, significant technical decisions, assumptions and known limitations.
- Read the relevant portions of these files before beginning a task.
- Do not silently modify project requirements or reinterpret agreed game mechanics.

## Engineering Principles

- Design for extensibility without implementing speculative functionality.
- Prefer simple, readable and idiomatic implementations.
- Preserve separation between game simulation, AI search, presentation and infrastructure.
- Maintain a single authoritative implementation of game rules and state transitions.
- Keep randomness explicit and simulations reproducible.
- Avoid unnecessary abstractions, dependencies, indirection and placeholder modules.
- Optimize based on measured performance rather than speculation.
- Preserve existing working functionality when introducing new features.

## Development Workflow

- Implement only the requested milestone.
- Inspect relevant existing code before making changes.
- Plan briefly, then proceed with implementation.
- Make reversible implementation decisions independently.
- Request clarification when an ambiguity materially affects game mechanics, architectural boundaries or correctness.
- Do not perform unrelated refactoring.
- Keep the repository executable and testable between milestones.

## Testing and Correctness

- Write focused tests for important behaviour, invariants and edge cases.
- Run relevant tests and resolve failures before declaring completion.
- Never weaken tests merely to accommodate an incorrect implementation.
- Report actual test results, including failures and untested behaviour.

## Documentation and Continuity

At the end of each milestone, update `DEVELOPMENT.md` with:

- Implementation progress.
- Significant technical decisions and their rationale.
- Assumptions or interpretations not explicitly established in the specification.
- Known limitations, unresolved issues and technical debt.
- Test results and relevant performance measurements.
- Information necessary to resume development in a new session.

Do not duplicate the README, source code or Git history. Record information that would otherwise be lost when the conversation ends.

Record every experiment or benchmark run in `EXPERIMENTS.md` (question, hypothesis, method, configuration, seeds, actual results, interpretation, limitations) and save its machine-readable output in `benchmarks/results/` without overwriting earlier results. Never report numbers that were not measured. `DEVELOPMENT.md` remains the implementation handoff and decision record; link to experiments rather than duplicating them.

## Hackathon Constraints

This is an AWS Winter Hacks submission, due at midnight IST on Sunday 2026-12-20 (see "Hackathon context" in `README.md`). Weigh every implementation decision against the submission requirements and the time remaining. Required are a public repository, a demo video under three minutes that visibly shows AWS, and a writeup listing the AI tools used. Prefer securing these deliverables over adding features.

## Context and Time Efficiency

This project is being developed under a hackathon deadline.

- Avoid exhaustive planning when a straightforward implementation is sufficient.
- Avoid repeatedly reading unchanged files.
- Keep progress reports concise and informative.
- Prioritize working end-to-end functionality over architectural sophistication.
- Stop when the requested milestone is complete.
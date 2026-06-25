# Development Workflow

## Purpose
This document defines how work is planned, implemented, reviewed, and merged for the
Enterprise Knowledge Hub. It is a Sprint 0 governance artifact and a prerequisite for
all implementation work.

## Source of Truth
1. plan.md is the canonical architecture and delivery plan.
2. docs/SPRINT_BOARD.md is the execution board.
3. Any scope or architecture change must update plan.md and the sprint board in the same PR.

## Branching Strategy
1. main: always releasable; protected branch.
2. feature branches: `feature/<sprint-id>-<short-name>` (for example `feature/s1-1-fastapi-skeleton`).
3. fix branches: `fix/<short-name>`.
4. docs branches: `docs/<short-name>`.
5. No direct commits to main.

## Commit Conventions
1. Use clear, imperative commit messages.
2. Reference the sprint story ID where applicable (for example `S1-2: add SQL migrations`).
3. Keep commits focused and logically scoped.

## Pull Request Flow
1. Open a PR from the feature branch into main.
2. The PR description must include:
   - linked sprint story ID
   - summary of changes
   - applicable instruction files referenced
   - applicable prompt templates used
   - test evidence (commands run and results)
3. PRs that affect security posture (anonymous exposure, input validation,
   ingestion sources) must include a completed security review.

## Required Checks (Quality Gates)
1. Lint passes (ruff).
2. Formatting verified (black).
3. Unit tests pass (pytest).
4. Integration tests pass for affected flows.
5. Security tests pass for security-affecting changes.
6. No guardrail violations (local-first, anonymous chat, grounded answers with citations and mandated fallback).

## Local Development Commands
1. Install backend dependencies: VS Code task "backend: install".
2. Run backend API: VS Code task "backend: run api".
3. Run frontend: VS Code task "frontend: run streamlit".
4. Lint: VS Code task "backend: lint".
5. Format: VS Code task "backend: format".
6. Test: VS Code task "backend: test".
7. Refresh the knowledge index (offline): from the repo root with
   `$env:PYTHONPATH = "backend"`, run `python -m scripts.ingest`.
8. Bake a tuned system prompt + generation parameters into an Ollama model
   (optional): from the repo root with `$env:PYTHONPATH = "backend"`, run
   `python -m scripts.create_modelfile`, then `ollama create` the printed model.
   Generation settings (`LLM_*`) live in `.env`; see the Admin Guide §8.3.
9. Benchmark generation latency (optional): from the repo root with
   `$env:PYTHONPATH = "backend"`, run `python -m scripts.benchmark_ollama`
   (add `--vision` for the image path). It reports the one-off model-load cost
   versus steady-state p50/p95. Keep models resident with `OLLAMA_KEEP_ALIVE`;
   see the Admin Guide §8.5.

## Definition of Done
1. Code is typed, linted, and unit-tested.
2. Security controls are enforced and tested where relevant.
3. Structured logging and error handling are present.
4. API contracts are versioned and documented.
5. Answers remain grounded with citations and the mandated fallback.
6. Acceptance criteria for the story are met.

## Sprint Ceremonies
1. Sprint planning: select stories from the board, confirm acceptance criteria.
2. Daily progress: update story status (Backlog, In Progress, In Review, Done).
3. Sprint review: validate exit criteria and demo outcomes.
4. Sprint retrospective: capture improvements for the next sprint.

## Gate Policy
1. No implementation PRs are accepted until Sprint 0 artifacts exist.
2. Each implementation PR must reference applicable instruction and prompt artifacts.
3. Guardrail violations block merge regardless of other approvals.

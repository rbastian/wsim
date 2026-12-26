# Project

This section gives the facts about this project. The prompt above refers to it as "the Project section". The prompt also uses names that this section defines, for example "the gate", `$PRIMARY` and `$CODER`.

The values of the names, the paths and the ship mode are in `.loop/loop.toml` on each machine, not in this file. `run.sh` adds them at the end of this section, in the "Roles and paths" block.

## What the project is

Wooden Ships & Iron Men (WSIM) is a digital version of the naval board game of the same name. Two players share one browser (hotseat): they plot movement in secret, the ships move at the same time, and then they fire broadsides, track damage and reload. The rules engine and the API are Python in `backend/`. The web UI is a separate React app in `frontend/`.

Out of scope: the loop must not change `.beads/issues.jsonl`, which is an old snapshot. The root `pyproject.toml` and `uv.lock` exist only for the loop tooling. The project's Python package, its dependencies and its tool settings are in `backend/pyproject.toml`, so dependency changes for the game go there.

## Roles

`$CODER` is the agent that implements beads. `$REVIEWER` is the agent that reviews them. Each name is the bead assignee that the agent's loop polls for. `$HUMAN` is the bd assignee for the human's queues: merge approval, acceptance and escalation. `BEAD_PREFIX` is the prefix of every bead ID in this project, and the watchers match bead IDs with it.

`CODER_ENGINE` is the CLI that the coder's loop runs on: `claude`, `codex`, `fw`, `agy` or `freehand`. `CODER_MODEL` is the coder's model for its engine. `REVIEWER_ENGINE` is the CLI that the reviewer's loop runs on: `claude`, `codex`, `fw`, `agy` or `freehand`. `REVIEWER_MODEL` is the reviewer's model for its engine. `fw` is a launcher that runs Claude Code on a Fireworks model, `agy` is the Antigravity CLI, and `freehand` is the Freehand harness. An empty model gives the default of the engine: `claude-opus-5-5` for the coder on `claude`, `claude-sonnet-5-5` for the reviewer on `claude`, and the CLI's default model on `codex` and `agy`. `fw` has no default, so an agent on `fw` must have a model, for example `deepseek-flash-latest[1m]`. `freehand` also has no default model. On `freehand`, the model picks the provider: `claude-*` for Anthropic, `gpt-*` for OpenAI and `gemini-*` for Google, for example `claude-opus-5-5`.

## Ship mode

`SHIP_MODE` is `pr` or `local`. `pr` is the default. `$CODER` pushes each branch to `origin` and opens a pull request against `main`. `$REVIEWER` reviews the branch and comments on the pull request. `$HUMAN` approves and merges it. `$BASE` is `origin/main`.

`local` is only for a repository with one user and no shared remote. `$REVIEWER` merges the branch into `main` in the primary checkout, and no pull request exists. `$BASE` is `main`.

`GITHUB_ACCOUNT` is the GitHub account that `$CODER` and `$REVIEWER` use in `pr` mode, for every `gh` command and every push. It is usually `$HUMAN`'s own account. The agents do not use separate bot accounts. `run.sh` pins this account at start: it exports the account's token as `GH_TOKEN`, and it checks that an SSH push uses the same account. In `local` mode the field is empty.

### Remote actions in `pr` mode

This list is the only place that says what each role can do on the GitHub remote. An action that is not on the list is not allowed.

- `$CODER` can push its own `feat/` branches to `origin`. After a rebase, it pushes with `git push --force-with-lease`, never with a plain `--force`. It can open a pull request against `main` with `gh pr create`, and it can read pull requests with `gh pr view`.
- `$REVIEWER` can read pull requests with `gh pr view`, and it can post comments with `gh pr comment`. It does not push, approve, merge, close, edit or label a pull request on GitHub, and it does not delete branches. A GitHub account cannot approve its own pull request, so the review result is a comment, not `gh pr review --approve`.
- `$HUMAN` approves and merges pull requests, deletes remote branches, and changes anything else on the remote, for example the settings, the releases and the tags.
- No agent pushes to `main`, creates or deletes tags or releases, changes the repository settings, or closes a pull request that another author opened.

## Paths

`PRIMARY` is the primary checkout, which belongs to `$HUMAN`. `CODER_WORKTREE` is the worktree of `$CODER`. `REVIEWER_WORKTREE` is the worktree of `$REVIEWER`.

There are no exceptions to the rule that agents do not write in the primary checkout.

## Tech stack

- Backend: Python 3.12, FastAPI, Pydantic v2 and uvicorn, run through `uv` from `backend/`. The gate pins Python 3.12, as CI does, because the locked `pydantic-core` does not build on Python 3.15.
- Backend checks: pytest, hypothesis, ruff and the `ty` type checker. `ty` is not a dependency in `backend/pyproject.toml`, so run it with `uvx`.
- Frontend: Node.js 20 or higher, React 19, TypeScript, Vite and React Router, run through `npm` from `frontend/`.
- Frontend checks: `tsc`, ESLint and Vitest.
- CI: `.github/workflows/ci.yml` runs the backend checks and tests, and the frontend type check, lint and build. It does not run the frontend tests, so the gate is the only check that runs them.

## Key directories

- `backend/wsim_core/`: the rules engine and the domain models.
- `backend/wsim_api/`: the FastAPI app.
- `backend/scenarios/`: the scenario files.
- `backend/tests/`: the pytest suite.
- `frontend/src/`: the React app, with its Vitest tests next to the code as `*.test.ts`.
- `docs/`: the product and technical requirements, the scenarios, the UX redesign and the accessibility audit.
- `.loop/`: the loop scripts and prompts.

## Format commands and gate

Format commands:

```bash
(cd backend && uv run --locked --python 3.12 --extra dev ruff format . && uv run --locked --python 3.12 --extra dev ruff check --fix .)
```

Run the gate from the root of the worktree. `npm run build` includes the type check (`tsc -b`). `npm ci` is part of the gate because each worktree needs its own `node_modules`.

The gate:

```bash
(cd backend \
  && uv run --locked --python 3.12 --extra dev ruff format --check . \
  && uv run --locked --python 3.12 --extra dev ruff check . \
  && uvx ty check wsim_core wsim_api \
  && uv run --locked --python 3.12 --extra dev pytest -q) \
&& (cd frontend && npm ci && npm run lint && npm run build && npm run test:run)
```

## External services

None. If a bead needs a service and it is unavailable, follow "When Things Go Wrong".

## Review method (for the reviewer)

The reviewer always runs the default method for its engine. List here only the checks that add to it, chosen by the files that the branch changes.

Most React components and pages in `frontend/src/` have no test. For a change to one of those files that no test covers, the coder records a manual check in an `Acceptance <k>:` note, and the reviewer applies the checks below instead of asking for a test.

- A change in `backend/wsim_core/`: compare the behavior with the rules in `docs/` and in the README.
- A change to a request or response model in `backend/wsim_api/` or `backend/wsim_core/models/`: make sure that the API client and the types in `frontend/src/` match.
- A change to the UI: check keyboard use and screen reader labels against `docs/ACCESSIBILITY_AUDIT.md`.

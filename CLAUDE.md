# BPS

This repo is public. Keep the shop's own details (prices, fees, costs, customer and staff names,
account numbers, live-data fixes) out of code, tests, docs and commit messages: write "the shop's
fee" or "set in Settings". Tests use made-up example values. See the `project-docs` skill.

## Docs map
- README: `README.md` (setup, running, settings, features)
- Backlog: `docs/BACKLOG.md`, task IDs `BPS-nnn`. NOW / NEXT / LATER / Done; a new Done row goes right after BPS-305 (newest first), as `- [x] BPS-nnn | Shipped on: YYYY-MM-DD | Notes: …`
- Decisions: `docs/DECISIONS.md`, IDs `DEC-nnn`, one short general line per decision; new ones go at the top of the newest block (above DEC-125, DEC-124, …)
- Workflow: `docs/WORKFLOW.md` (branch names, delivery steps, definition of done)
- Recovery: `docs/recovery_runbook.md` (update when backups or restore change)
- Design doc: the Systems Analysis and Design (SAD) doc, kept outside the repo (location in `CLAUDE.local.md`)
- Work log: local, not committed (location in `CLAUDE.local.md`)
- Private notes: a separate private repo with the detailed backlog and decision records, with the numbers and reasons (location in `CLAUDE.local.md`). Commit it at the same time as this repo.
- Public repo: yes

## Commits
The first line says what the shop gets, in plain words, then the test count and IDs, e.g.
`… +3 tests (243) (BPS-335, DEC-124).` Public doc updates go in the same commit as the code.

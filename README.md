# fastapi-pytest-mutation-sandbox

3,200 green tests. Do they catch anything?

A sandbox for mutation testing: the application is broken one small change at a time — a
comparison turned round, a refusal dropped, a query that forgets one of its conditions — and the
tests are run against each break. A break that every test lets through is a line nothing holds.

The application and its tests come from
[fastapi-pytest-speedrun](https://github.com/emsha13/fastapi-pytest-speedrun), where the same
suite was made fast: a team workspace on FastAPI, SQLAlchemy and Postgres, 201 tables and 360
routes. This is an experiment; the numbers here are not final.

- `mutation/breaks.py` — what counts as a break
- `mutation/plan.py` — which tests each break is tried on, by the coverage of every test
- `mutation/try_piece.py` — one machine's share: break, run, put back
- `mutation/report.py` — the results in one table, and whether the run can be trusted

It runs on GitHub Actions: the `mutation` workflow, started by hand.

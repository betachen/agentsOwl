# AGENTS.md

AgentsOwl is a Python 3.10+ CLI for cross-provider research collaboration with
no third-party Python dependencies. It supports worker/peer pairs and solo sessions.

Before designing, changing, or reviewing AgentsOwl itself, read and follow the
[AgentsOwl Constitution](docs/CONSTITUTION.md). Never impose its development
philosophy on target projects through prompts, skills, or templates.

- Keep repository policy authoritative; never turn feedback between worker and
  peer into an approval gate.
- Preserve compatibility aliases unless a migration document explains their removal.
- Runtime state belongs outside target repositories by default.
- Use only the Python standard library unless a new dependency is clearly justified.
- For code changes, run:
  - `PYTHONPATH=src python3 -m unittest discover -s tests -v`
  - `python3 -m compileall -q src tests`
  - `bash -n bin/agents-owl`
- The suite above fakes both clients. After changing delivery, session binding or
  the skill, `PYTHONPATH=src python3 tests/live_contract.py -v` checks the real
  ones. It starts sessions and uses the user's quota, so ask before running it.

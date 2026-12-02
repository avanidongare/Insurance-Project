# CLAUDE.md

This repository follows **Specification-Driven Development**. Before writing specs or code, read
`.claude/context.md` and every document it lists (skill.md, context/*, docs/*, the target service's specs/).

Rules:
- No functionality without a specification in `services/<svc>/specs/`. Update the spec first, then code.
- Respect `context/architecture-rules.md` and `context/coding-standards.md`.
- Implement one service at a time; a service is done only when specs, code, unit + integration tests,
  Dockerfile and README exist and `python scripts/run_quality_gates.py` passes.
- Use the subagents in `.claude/agents/` for their phase (specification, architecture review, backend,
  QA, security, AI).

Commands:
- Install: `pip install -r requirements-dev.txt && pip install -e shared`
- All tests: `pytest`
- Lint: `ruff check . && ruff format --check .`
- AI evals: `pytest tests/ai-evals -q`
- Local gates: `python scripts/run_quality_gates.py`

# Agent Context Contract

Every agent working in this repository (human or Claude) **must load these documents, in this order, before
producing any specification or code**:

1. `skill.md` — root specification (requirements, contracts, NFRs, roadmap)
2. `context/business-context.md` — business rules **BR-01 … BR-13** (authoritative)
3. `context/insurance-domain.md` — policy states, claim lifecycle, taxonomies, identifier formats
4. `context/architecture-rules.md` — AR-01 … AR-14 (non-negotiable)
5. `context/coding-standards.md`
6. `context/technical-context.md`
7. `context/glossary.md`
8. `docs/architecture.md`, `docs/service-map.md`, `docs/event-flow.md`
9. The target service's `services/<svc>/specs/*` (if present)

## Core invariants (quick reference — the files above are authoritative)

- Claim lifecycle: `SUBMITTED → IN_REVIEW → APPROVED | REJECTED → CLOSED`
- Policy states: `ACTIVE`, `EXPIRED`, `CANCELLED` (CANCELLED is terminal)
- Claims require an **ACTIVE** policy (BR-01)
- Claims **above ₹50,000 require an FIR** (BR-02)
- A policy **cannot be renewed after cancellation** (BR-03)
- **Fraud review** required above a **configurable** threshold (BR-04)
- AI recommends, adjusters decide (BR-13)

## SDD workflow

```
Specification → Architecture → Context → Agents → Implementation → Testing → Evaluation → Deployment
```

| Step | Agent | Gate to next step |
|---|---|---|
| Specification | `specification-engineer` | 5 spec files exist, every rule has an ID and ≥ 1 acceptance criterion |
| Architecture review | `architect` | spec conforms to AR-*, service boundaries, event catalogue |
| Implementation | `backend-engineer` / `fraud-ai-engineer` | code traces to spec IDs, ruff clean |
| Testing | `qa-engineer` | every AC-* covered, tests green |
| Security review | `security-engineer` | SEC-* checklist passed, bandit clean |
| Evaluation | `fraud-ai-engineer` + `qa-engineer` | AI eval thresholds met, no regressions |

**One service at a time.** A service is *complete* only when specs, implementation, unit + integration tests,
Dockerfile and README exist and CI is green. Do not start the next service before that.

## Conflict resolution
`context/business-context.md` > `skill.md` > service specs > code. If a conflict is found, stop and fix the
specification first; never "fix" it silently in code.

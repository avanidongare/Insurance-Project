# Coding Standards

## General
1. **Spec first.** No endpoint, rule or field without a line in `services/<svc>/specs/`. Reference rule IDs
   (`BR-*`, `CUS-BR-*`, `AC-*`) in docstrings of the code that enforces them.
2. Python 3.12, full type hints, `ruff check` and `ruff format` clean (line length 110).
3. Small functions (< 40 lines), no global mutable state except the app's settings object.
4. Names: modules `snake_case`, classes `PascalCase`, constants `UPPER_SNAKE`, enums as `StrEnum`.
5. Never use `float` for money — `decimal.Decimal`, quantised to `0.01`.
6. Datetimes are timezone-aware UTC (`datetime.now(UTC)`); dates for policy periods are `date`.

## Layering (see `architecture-rules.md`)
- Domain raises `DomainError` subclasses (`ValidationFailed`, `NotFound`, `Conflict`, `Forbidden`,
  `BusinessRuleViolation`, `Unauthorized`). The API layer maps them to RFC 7807 — routes never build error JSON.
- Use cases receive dependencies via constructor (repository, publisher, clock, settings). No `Depends` inside
  application code.
- Routers are thin: parse → call use case → map to response model.

## FastAPI
- Separate request (`*Request`) and response (`*Response`) Pydantic models; never return ORM objects.
- Request models: `extra="forbid"`, explicit `min_length/max_length`, `pattern` for identifiers.
- Every route declares `response_model`, `status_code`, `summary`, `responses` for documented errors and `tags`.
- Auth via `Depends(require_roles(...))` from `insurance_shared.security`.

## Persistence
- Repositories return domain entities, not ORM rows.
- One transaction per use case (`with uow:`); outbox rows added in the same transaction.
- Unique constraints enforced in DB **and** checked in the use case for a friendly error.

## Logging
- `logger = logging.getLogger(__name__)`; structured context via `extra={...}`.
- Never log passwords, tokens, raw request bodies, email/phone (redactor is a safety net, not a licence).

## Testing
- Test names: `test_<behaviour>_<condition>_<expected>`; docstring cites `AC-*` / `BR-*`.
- Unit tests: no I/O. Integration tests: TestClient + temp SQLite + in-memory bus.
- Use factories/fixtures; no shared mutable state between tests; no `time.sleep`.

## Git / review
- Conventional commits (`feat(customer): …`, `test(ai): …`), one logical change per commit.
- PR must link the spec section it implements; CI quality gates must be green.

# Rules for the coding agent: IAM Access Review Copilot

Read PRD.md, DESIGN.md, ARCHITECTURE.md, DATABASE.md and API.md before the first change. If they conflict with a request or each other, stop and ask.

## Before changing code
- Inspect the existing files and tests for the area. Reuse what is there.
- Work on one task from IMPLEMENTATION_PLAN.md at a time.
- Don't add features, dependencies or files the task doesn't need.

## Product rules that must never break
- A person makes every decision. No code path may save a decision without a user action.
- AI text and scores never change a finding, severity, suggestion, decision or removal. The rules, decision and removal code never read `ai_scores`.
- A removal needs a closed campaign and a final revoke decision, checked again just before it runs.
- Removal takes away one grant. Never add code that disables or deletes an account.
- Removal mode defaults to Off, and the protected list always wins.
- Every query runs with an organisation set. Never bypass row-level security, not even in the worker.
- Personal fields never go to the AI provider.
- `audit_events` and `decisions` are append-only.
- Emails never contain names, systems or entitlements of the reviewed access.
- Repository data is synthetic. Never commit a real access export.

## Code
- Python with full type hints; `mypy --strict` passes. No `Any` without a comment that says why.
- Routes stay thin, business rules live in services, and detection rules are pure functions.
- Names say what the thing is: `launch_campaign`, not `process`.
- Comments explain why, not what.
- Raise the typed errors from ARCHITECTURE.md. Never swallow an exception.

## Templates and styles
- Use the shared template macros and CSS tokens. No inline styles, inline scripts or new colours.
- Never mark imported or AI text as safe HTML.

## Security
- Every new route declares its roles and gets an allow test and a deny test.
- Use SQLAlchemy expressions, never string-built SQL.
- Secrets come from the environment. Never log passwords, tokens, keys or request bodies.

## Connectors and jobs
- Read vendor documentation before writing a call. Don't guess endpoints or permissions.
- Automated tests never call a real Okta, Entra ID, AWS, email or AI service.
- Never run a removal against a real account without the owner's clear approval for that run.
- Handlers must be safe to run twice. Payloads hold IDs, never secrets.

## Database
- A new table needs `organisation_id`, a row-level security policy and a cross-organisation test.
- Schema changes need an Alembic migration and an update to DATABASE.md in the same commit.
- Never edit a migration that is already on `main`.

## Tests
- Write or update tests with each change. A bug fix starts with a failing test.
- Never delete, skip or loosen a test to make it pass.
- Before saying a task is done, run lint, type checks and the affected tests, and report the real output.

## Dependencies
- Prefer the standard library. A new package needs a reason in the pull request.

## Documentation and Git
- Update the matching document when behaviour changes.
- One task per branch, small commits, and messages in the form "Add dormant access rule".
- No unrelated formatting or refactoring in a feature change.
- Never force-push `main`.

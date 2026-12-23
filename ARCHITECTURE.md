# IAM Access Review Copilot: Architecture

## 1. Summary

One Python codebase that runs as two processes: a web app and a background worker. One PostgreSQL database holds the data and the job queue. Pages are rendered on the server, and one command starts the demo.

## 2. Tech stack

| Area | Choice | Why |
|---|---|---|
| Language | Python 3.12 or newer | Common in security teams |
| Web | FastAPI with Jinja2 templates | Typed, small, no separate frontend build |
| Data | PostgreSQL 17 through SQLAlchemy 2, migrations with Alembic | Row-level security keeps organisations apart, and it can hold the job queue |
| Background jobs | A `jobs` table and one worker process | Syncs, emails, removals and scores are slow or must be retried; no extra queue server needed |
| Outside systems | httpx for Okta and Microsoft Graph, boto3 for AWS | One small HTTP client and the official AWS library |
| Company sign-in | Authlib | Tested OpenID Connect client; sign-in security should not be hand-written |
| Secret storage | cryptography (AES-256-GCM) | Encrypts connector credentials |
| Validation | Pydantic 2 | Same models for files, forms and settings |
| Forms | python-multipart | FastAPI needs it to read form posts |
| Passwords | argon2-cffi | Current password hashing standard |
| Styles | One hand-written CSS file with the DESIGN.md tokens | No CSS framework needed |
| Tests | pytest, Playwright for Python | Unit, route and browser tests |
| Quality | Ruff, mypy in strict mode, pip-audit | Fast checks in CI |

Exact versions are pinned in a lock file when the project is set up.

## 3. Structure and data flow

```mermaid
flowchart LR
  B[Browser] --> R[Routes]
  R --> S[Services]
  S --> K[Rules engine]
  S --> D[(PostgreSQL)]
  S --> A[Audit log]
  D --> W[Worker]
  W --> S
  W -. optional .-> C[Okta, Entra ID, AWS]
  W -. optional .-> M[Email]
  S -. optional .-> L[AI provider]
```

- **Routes** read input, check the role and render a page. They hold no business rules.
- **Services** own transactions, ownership checks and audit events.
- **Rules** are pure functions: snapshot data in, findings out. They do not touch the database. They run once, when a snapshot is saved, so its findings never change.

## 4. Folder structure

```text
app/
  main.py            application setup
  config.py          settings from the environment
  db.py              engine and session
  models/            tables
  routes/            one file per area
  services/          imports, campaigns, decisions, evidence, audit, ai, drafts
  rules/             one file per rule, and the conflicts new organisations start with
  connectors/        one file per system, one shared interface
  jobs/              worker loop and one handler per job type
  security/          passwords, sessions, CSRF, permissions
  templates/  static/
migrations/
sample_data/         generator and the list of planted problems
tests/               unit/  routes/  browser/
```

## 5. Database interaction

One session per request. Services commit once per action, with the audit event in the same transaction. Each transaction first sets the current organisation, which row-level security uses to filter every table. The worker does the same for each job. If no organisation is set, queries return nothing. The schema is in DATABASE.md.

## 6. Authentication and authorization

- Email and password sign-in. Server-side sessions with a random token in a `Secure`, `HttpOnly`, `SameSite=Lax` cookie. Only the token's hash is stored. `Secure` can be turned off for local HTTP only.
- Sessions end after 30 minutes idle or 8 hours in total.
- Every route declares its allowed roles in `security/access.py`. The app refuses to start if one doesn't.
- An admin sets a new user's first password. People change it themselves afterwards, which ends all their other sessions.
- Services check that a review item belongs to the reviewer or their current delegate. Any other item returns 404.
- Company sign-in uses OpenID Connect with the authorization code flow, PKCE, state and nonce. Users are matched by issuer and subject, never by email, because some providers don't verify email addresses.
- When company sign-in is required, password sign-in is refused for everyone except the emergency admin.

## 7. AI drafts and scores

- Off unless `AI_PROVIDER`, `AI_MODEL` and `AI_API_KEY` are all set. The provider sits behind one small interface. The only one so far is `anthropic`, called through its official library, which handles sign-in, schemas and error types.
- Sent: rule, entitlement, application, dates and flags. Not sent: names, emails, usernames or employee IDs. Entitlement and application names are sent as imported, so leave AI off if a system puts people's names in them.
- Imported text is untrusted. It is passed as data, and the model has no tools.
- The reply must match a schema and be 500 characters or fewer. Otherwise the template draft stays.
- Drafts are asked for only on flagged items, because the text describes the findings. `used_ai_draft` is kept with the decision and is in the evidence pack.
- Timeout is 15 seconds with no automatic retry. No database connection is held while waiting.
- Scores use the same reduced data and run as a background job. The reply must hold a whole number from 0 to 100 and up to three reasons, each naming a fact that was sent. Anything else becomes "No score".
- Scores live in their own table. The rules, decision and removal code never read it.
- Each score stores the model and prompt version, so the evaluation can be repeated.

## 8. Configuration

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | Yes | App and worker connection |
| `MIGRATION_DATABASE_URL` | For migrations | Account that may change the schema |
| `SECRET_KEY` | Yes | Signs CSRF tokens |
| `COOKIE_SECURE` | No | Default true; false only for local HTTP |
| `DORMANT_DAYS` | No | Default 90 |
| `BASE_URL` | From release 2.0 | Links in emails and sign-in redirects |
| `ENCRYPTION_KEY` | For connectors or company sign-in | Encrypts stored credentials |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | No | Turn on email |
| `AI_PROVIDER`, `AI_MODEL`, `AI_API_KEY` | No | Turn on AI drafts and scores |

The app refuses to start when a required value is missing. `.env.example` lists names only.

## 9. Error handling

Services raise typed errors (`NotFound`, `Forbidden`, `Conflict`, `Invalid`). One handler maps them to pages and status codes. Unexpected errors show a reference ID and are logged without request bodies. For a database error, the log keeps the place and the error code but not the message, because PostgreSQL repeats the refused row in it.

## 10. Security boundaries

| Boundary | Control |
|---|---|
| Browser to app | Session, CSRF token on every POST, output escaping, strict Content-Security-Policy |
| Uploads | CSV only, 5 MB per file. Kept only in memory or an unnamed temporary file during the import |
| Exports | Cells starting with `=`, `+`, `-`, `@`, tab or carriage return are prefixed so spreadsheets don't run them |
| App to AI provider | Reduced data, no tools, checked output |
| Between organisations | Row-level security, plus an organisation check in services |
| App to connected systems | Separate read and removal credentials, encrypted, never shown again after saving |
| Outbound requests | Okta, Graph and sign-in addresses must be HTTPS; private and local addresses are refused outside the demo |
| Audit log | No update or delete path in code, database triggers, hash chain |

The hash chain detects edits and missing events, except events removed from the very end. It cannot stop someone with full control of the database from rebuilding the whole chain. The evidence manifest records the final hash so an exported copy can be compared.

## 11. Testing

- Unit: every rule with a trigger case, a clean case and its boundary (89 and 90 days).
- Routes: every permission, allowed and denied; imports; decisions.
- Browser: the core journeys, plus accessibility checks.
- Organisations: for every route and job, a user from organisation B asks for organisation A's record and gets nothing. One test tries this with the service check switched off, to prove the database blocks it too.
- Connectors: automated tests use a simulated service. A separate manual run uses real test accounts and is recorded in the README.
- Removal: a table of every condition that must block it.
- Ground truth: the generator's planted cases against the findings.

## 12. Deployment

A Dockerfile and `docker compose up` for the local demo: web, worker, PostgreSQL and a local mail viewer. Migrations run as their own step with their own database account. CI runs lint, types, tests, pip-audit and an image build.

To run it for real people instead of as a demo:

- Put it behind a proxy that handles HTTPS, and leave `COOKIE_SECURE` on. The app then also tells browsers to use only HTTPS.
- Set `FORWARDED_ALLOW_IPS` to the proxy's address. Otherwise everyone seems to come from one address, and 20 wrong passwords in 15 minutes block sign-in for all.
- Run one web process, because the attempt limits are counted in its memory.
- Watch `/health`, which returns 503 when the database can't be reached, and errors in the log.
- Follow DATABASE.md section 10 for backups.

## 13. Connectors

Every connector offers the same four operations: test, read people, read accounts and grants, and remove one grant. People can be read from Okta and Entra ID only.

| System | Read credential | Removal credential |
|---|---|---|
| Okta | Service app with read-only scopes | Separate service app that can manage groups and roles |
| Entra ID | App registration with read-only Graph permissions | Separate app registration that can change group members and directory roles |
| AWS | Role with IAM read-only actions | Separate role limited to removing users from groups and detaching user policies |

Exact scopes are confirmed against each vendor's documentation when the connector is built. AWS uses role assumption with an external ID, not stored access keys.

Reads follow page links and respect rate-limit headers. They retry up to 3 times, because reading twice is harmless.

## 14. Background jobs

- The worker takes one job at a time with a row lock, so two workers can never run the same job.
- Job types: `sync`, `send_email`, `schedule_reminders`, `remove_grant`, `score_campaign`.
- Sync, email and score jobs retry up to 3 times with growing delays. A failed job stays visible to admins.
- Emails have a unique key per campaign, reviewer and day, which prevents repeats in normal running. A crash between sending and saving could still repeat one email.

## 15. Removal flow

```mermaid
flowchart LR
  C[Campaign closed] --> P[Build batch from revoke decisions]
  P --> G{Mode, limit, protected list}
  G -->|Confirm| H[Admin confirms]
  G -->|Automatic| Q[One job per grant]
  H --> Q
  Q --> K[Check, remove, check again]
  K --> R[Record result and audit event]
```

Each job re-checks the decision, mode and protected list just before acting. After a timeout it checks whether the grant is gone before trying again, so a removal is never assumed.

## 16. Later, not now

More connectors, SAML, SCIM and several workers. PostgreSQL and the job table already allow more than one worker.

# IAM Access Review Copilot: API

## 1. Style

The browser uses server-rendered pages and form posts. There is no public JSON API. A successful POST redirects to a GET page.

## 2. Authentication

All routes need a session except `/login`, `/sso/*`, `/invite/{token}`, `/health` and static files. All POST requests need a CSRF token. Signed-out users go to `/login`.

## 3. Routes

| Method and path | Purpose | Roles |
|---|---|---|
| GET, POST `/login` | Sign in | Public |
| POST `/logout` | End the session | All |
| GET, POST `/password` | Change your own password; ends your other sessions | All |
| GET `/` | Redirect to the role's first page | All |
| GET `/snapshots` | List | Admin, auditor |
| GET, POST `/snapshots/new` | Import three files (release 2.0 adds starting a sync) | Admin |
| GET `/snapshots/{id}` | Counts, missing data and findings | Admin, auditor |
| GET `/campaigns` | List | Admin, auditor |
| GET, POST `/campaigns/new` | Launch; `snapshot` chooses the snapshot, the newest one by default | Admin |
| GET `/campaigns/{id}` | Progress and results | Admin, auditor |
| POST `/campaigns/{id}/close` | Close | Admin |
| GET `/campaigns/{id}/revocations.csv` | Revoke list, closed campaigns only | Admin, auditor |
| GET `/campaigns/{id}/evidence.zip` | Evidence pack, closed campaigns only | Admin, auditor |
| GET `/reviews` | My queue | Admin, reviewer |
| GET `/reviews/{id}` | One item | Assigned user or delegate |
| POST `/reviews/{id}/decision` | Save a decision | Assigned user or delegate |
| POST `/reviews/{id}/draft` | AI draft, returns JSON | Assigned user or delegate |
| GET, POST `/campaigns/{id}/delegations` | See or create a delegation | Admin, reviewer (own items) |
| POST `/delegations/{id}/revoke` | End a delegation | Admin, or the reviewer who made it |
| POST `/campaigns/{id}/scores` | Request AI scores | Admin |
| GET `/campaigns/{id}/removals` | Preview and results | Admin, auditor |
| POST `/campaigns/{id}/removals/confirm` | Confirm the batch | Admin |
| POST `/removals/{id}/retry` | Try a failed removal again | Admin |
| GET, POST `/connectors` | List, create | Admin |
| GET, POST `/connectors/{id}` | View, change; secrets are never shown | Admin |
| POST `/connectors/{id}/test` | Test the connection | Admin |
| GET, POST `/connectors/{id}/protected` | Protected list | Admin |
| GET, POST `/settings` | Company sign-in and removal limit | Admin |
| GET `/jobs/{id}` | Progress, returns JSON | Admin |
| GET `/sso/start`, GET `/sso/callback` | Company sign-in | Public |
| GET, POST `/invite/{token}` | Accept an invitation | Public, one use |
| GET `/audit` | Events and verification result | Admin, auditor |
| GET `/users`, POST `/users` | List, create | Admin |
| POST `/users/{id}` | Change role or active state | Admin |
| GET `/health` | Database check | Public, no details |

An admin cannot deactivate or demote the last active admin. A record from another organisation always returns 404, and so does a malformed ID.

Confirming removals sends the batch's hash. If the batch changed since the preview, the request returns 409 and shows the new preview.

## 4. Formats

### Import files

| File | Columns |
|---|---|
| identities.csv | employee_id, full_name, email, department, status, manager_employee_id |
| accounts.csv | application, username, employee_id, enabled, mfa_enabled, created_on, last_sign_in_on |
| grants.csv | application, username, entitlement, privileged |

UTF-8 with a header row. Dates are `YYYY-MM-DD`. Booleans are `true` or `false`. Columns can be in any order, but all of them must be there and no others.

Blank `mfa_enabled` and `last_sign_in_on` mean the system gave no data. Write `never` in `last_sign_in_on` for an account that has never been used. `manager_employee_id` and the `employee_id` of an account may also be blank. No date can be later than the day the files were exported.

Every problem is listed with its file, row and column, up to the first 200, along with the total. An `employee_id` in accounts.csv that has no identity marks the account as orphaned; it is not an import error.

### Decision form
`outcome` (`keep` or `revoke`), `reason`, `csrf_token`, and `used_ai_draft`, which is `1` if the reviewer copied an AI draft into the reason.

### Draft response
Success: `{"draft": "text", "source": "ai"}`. Failure: `{"error": "draft_unavailable"}` with status 503, or 429 after too many requests. AI being off counts as a failure. The other errors in section 5 return their normal page, for example 409 for an item that no check flagged.

### Evidence pack
| File | Contents |
|---|---|
| decisions.csv | Every decision in the campaign. `final` is false for those that were changed later |
| findings.csv | What the checks found in the campaign's applications |
| revocations.csv | The access to remove, the same as the separate revoke list |
| removals.csv | Results of automatic removal, from phase 13 on |
| audit_events.jsonl | The organisation's whole audit log, because the hash chain can only be checked from its start. The last event is this export |
| manifest.json | SHA-256 hash of each file, the final audit hash, and whether the log was intact |

To check a pack, unzip it, run `sha256sum *` and compare the results with `manifest.json`. Keep a copy of the manifest somewhere else, because someone who changes a file could also change the manifest beside it.

CSV files are UTF-8 with a byte order mark, and times are UTC. A cell that a spreadsheet could run as a formula starts with an apostrophe.

## 5. Errors

| Status | When |
|---|---|
| 400 | Missing or wrong CSRF token |
| 403 | Role not allowed |
| 404 | Not found, or an item assigned to someone else |
| 409 | Campaign already closed, or closing with undecided items; downloads from an open campaign; removal batch changed |
| 413 | File too large, or a form above 64 KB |
| 422 | Invalid input or a wrong email or password; the form is shown again with messages |
| 429 | Too many attempts |
| 500 | Unexpected; reference ID only |

## 6. Pagination and filters

Lists show 50 rows. Parameters: `page`, plus `severity` and `rule` on findings, `status` on reviews, and `action` on the audit log. Unknown values are ignored.

## 7. Rate limits

- Sign-in: 5 failures per email and 20 per address in 15 minutes.
- Changing a password: 5 wrong current passwords per user in 15 minutes.
- AI drafts: 10 per user per minute. AI scoring: one running job per campaign.
- Company sign-in and invitations: 20 per address in 15 minutes.
- Connector tests: 5 per minute per organisation.

Counters are in memory, which is enough for one web process.

## 8. External services

All calls are made by the server or worker. Credentials and limits are in ARCHITECTURE.md sections 7 and 13. There are no incoming webhooks.

| Service | Used for | Timeout | If it fails |
|---|---|---|---|
| Okta, Microsoft Graph | Read people, accounts and grants; remove a grant | 30 s per request | Sync: retry, then fail with no snapshot. Removal: check the real state, then mark failed |
| AWS IAM and STS | Read and remove grants | 30 s per request | Same as above |
| OpenID Connect provider | Sign-in | 10 s | Message on the sign-in page; emergency admin still works |
| SMTP server | Email | 15 s | Retry, then show as failed to admins |
| AI provider | Drafts and scores | 15 s | Template draft, or "No score" |

Rate-limit replies (429) wait for the time the service asks for, up to 60 seconds.

## 9. Environment variables

Listed in ARCHITECTURE.md section 8. None reach the browser.

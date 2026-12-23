# IAM Access Review Copilot: Database

## 1. Technology

PostgreSQL 17. IDs are `bigint` identity columns. Times are `timestamptz` in UTC, dates are `date`, and JSON is `jsonb`.

**Every table except `organisations` and `jobs` has `organisation_id`** (FK organisations, required), even where it is not repeated below. Foreign keys between these tables include it, so a row can never point into another organisation. "Unique" means unique within the organisation unless stated.

Columns and tables marked for release 2.0 below are added by the phase that uses them: `removal_batch_limit`, `sso_required`, `sso_subject`, `is_emergency_admin`, `connector_id`, `external_id` and `delegation_id`. Until company sign-in exists, `password_hash` is required.

## 2. ER diagram

```mermaid
erDiagram
  organisations ||--o{ users : has
  organisations ||--o{ connectors : has
  organisations ||--o| identity_providers : signs_in_with
  connectors |o--o{ accounts : read_from
  campaigns ||--o{ delegations : allows
  review_items ||--o| removals : leads_to
  review_items ||--o{ ai_scores : receives
  campaigns ||--o{ emails : sends
  users ||--o{ sessions : has
  users ||--o{ snapshots : imports
  snapshots ||--o{ identities : contains
  snapshots ||--o{ accounts : contains
  identities |o--o{ accounts : owns
  accounts ||--o{ grants : has
  snapshots ||--o{ findings : produces
  accounts ||--o{ findings : about
  grants |o--o{ findings : about
  snapshots ||--o{ campaigns : reviewed_in
  campaigns ||--o{ review_items : contains
  grants ||--o{ review_items : reviewed_as
  users ||--o{ review_items : assigned
  review_items ||--o{ decisions : receives
```

## 3. Tables

### organisations
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| name | text | unique across the installation |
| removal_batch_limit | integer | default 25, above 0 |
| sso_required | boolean | default false |
| created_at | timestamptz | required |

### users
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| email | text | unique across the installation, lower case |
| display_name | text | required |
| password_hash | text | Argon2id, null for company sign-in only |
| sso_subject | text | nullable, unique; the provider's ID for this person |
| is_emergency_admin | boolean | default false, at most one per organisation, must be an admin |
| role | text | `admin`, `reviewer` or `auditor` |
| is_active | boolean | default true |
| created_at | timestamptz | required |

### sessions
| Column | Type | Rules |
|---|---|---|
| token_hash | text | PK, SHA-256 of the cookie token |
| user_id | bigint | FK users |
| created_at, last_seen_at, expires_at | timestamptz | required |

### snapshots
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| name | text | unique |
| source | text | `csv` or `connectors` |
| taken_on | date | required; dormancy is measured from it |
| imported_by | bigint | FK users, null for the setup command |
| imported_at | timestamptz | required |

### identities
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| snapshot_id | bigint | FK snapshots |
| employee_id | text | unique within the snapshot |
| full_name, email, department | text | required |
| status | text | `active` or `terminated` |
| manager_employee_id | text | nullable |

### accounts
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| snapshot_id | bigint | FK snapshots |
| identity_id | bigint | FK identities, null means orphaned |
| application | text | required |
| username | text | unique with snapshot and application |
| is_enabled | boolean | required |
| mfa_enabled | boolean | null means unknown |
| connector_id | bigint | FK connectors, null for CSV |
| external_id | text | the system's own ID, null for CSV |
| created_on | date | required |
| last_sign_in_on | date | null means never, if known |
| last_sign_in_known | boolean | false means the system gave no data |

### grants
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| account_id | bigint | FK accounts |
| entitlement | text | unique with account |
| is_privileged | boolean | required |
| external_id | text | needed to remove it, null for CSV |

### sod_rules
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| application_a, entitlement_a, application_b, entitlement_b | text | the pair is unique |
| reason | text | shown to reviewers |

Copied from a file in the repository when an organisation is created. There is no editing screen.

### findings
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| snapshot_id | bigint | FK snapshots |
| account_id | bigint | FK accounts |
| grant_id | bigint | FK grants, null when it concerns the whole account |
| rule | text | one of the six rule names |
| severity | text | `critical`, `high` or `medium` |
| facts | jsonb | the values that triggered the rule, without names |

PRIV_NO_MFA has one finding per privileged grant. SOD_CONFLICT has one for each of the two grants, because they can go to different reviewers.

### campaigns
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| snapshot_id | bigint | FK snapshots |
| name | text | unique |
| applications | jsonb | at least one |
| scope | text | `all` or `flagged_and_privileged` |
| fallback_reviewer_id | bigint | FK users |
| due_on | date | required |
| status | text | `open` or `closed` |
| created_by, created_at, closed_by, closed_at | | closed values are set together |

### review_items
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| campaign_id, grant_id | bigint | FKs, unique together |
| reviewer_id | bigint | FK users |
| suggestion | text | `keep`, `revoke` or null |
| template_draft | text | nullable |

### decisions
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK, the highest per item is current |
| review_item_id | bigint | FK review_items |
| outcome | text | `keep` or `revoke` |
| reason | text | nullable, 10 to 500 characters when present |
| used_ai_draft | boolean | default false |
| delegation_id | bigint | FK delegations, set when a delegate decided |
| decided_by, decided_at | | FK users, time |

### audit_events
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| sequence | bigint | per organisation, no gaps, unique |
| occurred_at | timestamptz | required |
| actor_id | bigint | FK users, null for failed sign-ins |
| action, object_type, object_id | text | required |
| details | jsonb | no secrets, no reason text |
| previous_hash, event_hash | text | SHA-256 chain |

### connectors
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| kind | text | `okta`, `entra` or `aws` |
| name | text | unique |
| settings | jsonb | addresses and IDs, no secrets |
| read_credential, removal_credential | bytea | encrypted; removal is nullable |
| removal_mode | text | `off`, `confirm` or `automatic`; must be `off` without a removal credential |
| privileged_entitlements | jsonb | list |
| last_tested_at, last_test_ok | timestamptz, boolean | nullable |

### protected_access
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| connector_id | bigint | FK connectors |
| external_account_id, entitlement | text | at least one is set |
| reason | text | required |

### identity_providers
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK, one per organisation |
| issuer, client_id | text | required |
| client_secret | bytea | encrypted |

### invitations
| Column | Type | Rules |
|---|---|---|
| token_hash | text | PK |
| user_id | bigint | FK users |
| expires_at, used_at | timestamptz | used_at nullable |

### delegations
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| campaign_id | bigint | FK campaigns |
| from_user_id, to_user_id | bigint | FK users, must differ |
| starts_at, ends_at | timestamptz | end after start |
| created_by, revoked_at | bigint, timestamptz | revoked_at nullable |

Only one active delegation per reviewer and campaign.

### removals
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| review_item_id | bigint | FK review_items, unique, so a grant is queued only once |
| decision_id | bigint | FK decisions, the final revoke decision |
| status | text | `awaiting_confirmation`, `queued`, `removed`, `already_gone`, `protected` or `failed` |
| confirmed_by, confirmed_at | bigint, timestamptz | null in automatic mode |
| finished_at, error_code | timestamptz, text | nullable |

### ai_scores
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK, the highest per item is current |
| review_item_id | bigint | FK review_items |
| score | smallint | 0 to 100, null means no score |
| reasons | jsonb | up to three |
| model, prompt_version | text | required |
| created_at | timestamptz | required |

### emails
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| campaign_id, user_id | bigint | nullable campaign for invitations |
| kind | text | `launch`, `due_soon`, `due`, `overdue` or `invitation` |
| send_key | text | unique; stops repeats |
| status, sent_at | text, timestamptz | `queued`, `sent` or `failed` |

### jobs
| Column | Type | Rules |
|---|---|---|
| id | bigint | PK |
| organisation_id | bigint | FK organisations, null only for the reminder schedule |
| type | text | one of the job types in ARCHITECTURE.md |
| payload | jsonb | IDs only, never secrets |
| status | text | `queued`, `running`, `done` or `failed` |
| attempts, run_after | integer, timestamptz | required |
| locked_at, last_error_code | timestamptz, text | nullable |

## 4. Indexes

`organisation_id` comes first in every index on a table that has it.

| Index | Query it serves |
|---|---|
| review_items (reviewer_id, campaign_id) | A reviewer's queue |
| decisions (review_item_id, id) | Current decision and history |
| findings (snapshot_id, severity) | Snapshot summary |
| findings (account_id) | Evidence on a review item |
| grants (account_id) | Loading an account |
| accounts (snapshot_id, application) | Campaign launch |
| sessions (expires_at) | Clearing old sessions |
| sessions (user_id) | Ending a user's sessions |
| jobs (run_after) where status is queued | The worker's next job |
| delegations (to_user_id, campaign_id) | A delegate's queue |
| removals (status) | Removal screen |
| ai_scores (review_item_id, id) | Current score |
| accounts (connector_id, external_id) | Matching live accounts |

## 5. Rules kept in the service layer

- Whether a reason is required depends on findings, so the service checks it.
- No decisions after a campaign closes.
- A removal needs a closed campaign and a current revoke decision.
- A delegate must be active, in the same organisation, and not the subject of the item.
- REVOKED_STILL_PRESENT matches earlier revokes by application, username and entitlement. The latest closed campaign counts, so access that a later campaign kept is not flagged. Only the day of an export is known, so a campaign that closed on that day counts as earlier.
- A campaign covers grants. An account without any grants can have findings, but it has nothing to review.

## 6. Ownership and authorization

Row-level security is on, and forced, for every table with `organisation_id` except `jobs`. The policy compares the row with the organisation set for the transaction. `organisations` has the same protection on its own `id`. The app's database account does not own the tables and cannot bypass the policies.

Three narrow lookups run before the organisation is known. Each is a database function that runs as the table owner and returns one value: `organisation_for_email` and `organisation_for_session` return an organisation's ID, and `installation_has_users` returns true or false. Invitations will add one more. `jobs` holds only IDs, and the worker sets the organisation before it touches anything else.

Inside an organisation, reviewer queries also filter by reviewer or active delegation in the service.

## 7. Sensitive data

Names, emails and access data are personal data. Real exports must never be committed: `data/` is ignored by Git. Passwords, session tokens and invitation tokens are stored only as hashes. Connector and sign-in secrets are encrypted with a key kept outside the database. AI requests contain no personal fields.

## 8. Append-only audit

Triggers reject updates and deletes on `audit_events` and `decisions`, and on the four snapshot tables (`snapshots`, `identities`, `accounts`, `grants`) and `findings`. Each hash covers the event's fields plus the previous hash in the same organisation. Writing an event locks the organisation's chain briefly, so the order is always clear. A failed sign-in with an unknown email belongs to no organisation, so it goes to the server log without the address.

## 9. Migrations and seed data

Alembic migrations, one per change, tested from an empty database in CI. A seed command creates two demo organisations, so separation can be seen, each with three demo users and a synthetic snapshot. Every new organisation gets the conflict rules from `app/rules/conflict_rules.csv`. It prints generated passwords once and refuses to run on a database that has users. A second command creates a real organisation and its first admin.

## 10. Backup and recovery

Back up as the table owner, and restore into an empty database on a server that already has the `app` role (`docker/init-app-role.sh` creates it):

```bash
docker compose exec -T db pg_dump -U owner --format custom access_review > backup.dump
docker compose exec -T db createdb -U owner restored
docker compose exec -T db pg_restore -U owner --exit-on-error -d restored < backup.dump
```

A backup holds personal data, so store it encrypted. Keep the encryption key separately: without it, connector credentials must be entered again. A restore is complete when every organisation's audit chain verifies. After a restore, set removal modes to Off until an admin has checked the queue.

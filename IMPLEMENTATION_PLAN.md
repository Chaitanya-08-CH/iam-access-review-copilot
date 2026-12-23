# IAM Access Review Copilot: Implementation Plan

Each phase ends with a working, tested application. Phases 1 to 8 make release 1.0. Phases 9 to 15 make release 2.0.

## Phase 1: Foundation
- **Goal:** the app starts and CI is green.
- **Tasks:** 1.1 project, lock file, lint, types, tests. 1.2 settings with startup checks. 1.3 base layout, tokens, error pages. 1.4 health route, Docker Compose with PostgreSQL, CI.
- **Modules:** `app/main.py`, `config.py`, `templates/`, `static/`
- **Needs:** approved documents
- **Database/API:** `/health`
- **Tests:** settings, health, error page
- **Done when:** a fresh clone starts with one command

## Phase 2: Organisations, sign-in, roles and audit log
- **Goal:** every later feature is protected and recorded.
- **Tasks:** 2.0 organisations, row-level security and the cross-organisation test helper. 2.1 users and sessions. 2.2 sign-in, sign-out, expiry, rate limit. 2.3 role declarations and CSRF. 2.4 hash-chained audit log. 2.5 user management. 2.6 changing your own password.
- **Modules:** `security/`, `services/audit.py`, `routes/auth.py`, `routes/users.py`
- **Needs:** phase 1
- **Database/API:** organisations, users, sessions, audit_events; `/login`, `/logout`, `/users`, `/audit`
- **Tests:** organisations cannot see each other, role matrix, expiry, CSRF, tampering breaks verification
- **Done when:** a route without declared roles, or a table without a policy, fails the build

## Phase 3: Synthetic data and import
- **Goal:** a snapshot can be loaded and trusted.
- **Tasks:** 3.1 generator with planted cases and a truth file. 3.2 CSV validation. 3.3 import page and error table.
- **Modules:** `sample_data/`, `services/imports.py`, `routes/snapshots.py`
- **Needs:** phase 2
- **Database/API:** snapshots, identities, accounts, grants; snapshot routes
- **Tests:** good files, each kind of bad row, size limit, nothing saved after an error
- **Done when:** 5,000 grants import within the PRD limit

## Phase 4: Findings
- **Goal:** risky access is flagged with evidence.
- **Tasks:** 4.1 rule interface and five snapshot rules. 4.2 conflict rule seed. 4.3 findings page.
- **Modules:** `rules/`, `templates/snapshots/`
- **Needs:** phase 3
- **Database/API:** sod_rules, findings
- **Tests:** trigger, clean and boundary per rule; full comparison with the truth file
- **Done when:** every planted case is found and clean identities have none

## Phase 5: Campaigns and reviews
- **Goal:** the main journey works end to end.
- **Tasks:** 5.1 launch and assignment. 5.2 queue and item page. 5.3 decisions and history. 5.4 progress and closing. 5.5 REVOKED_STILL_PRESENT rule.
- **Modules:** `services/campaigns.py`, `services/decisions.py`, `routes/reviews.py`
- **Needs:** phase 4
- **Database/API:** campaigns, review_items, decisions; campaign and review routes
- **Tests:** own access never self-assigned, other reviewers' items hidden, no changes after closing
- **Done when:** a browser test runs a full campaign

## Phase 6: Evidence
- **Goal:** an auditor can verify the result.
- **Tasks:** 6.1 revoke list. 6.2 evidence pack and manifest. 6.3 audit filters.
- **Modules:** `services/evidence.py`, `routes/audit.py`
- **Needs:** phase 5
- **Database/API:** export routes
- **Tests:** hashes match, spreadsheet formulas neutralised, roles enforced
- **Done when:** a changed file no longer matches the manifest

## Phase 7: AI drafts (only if D2 is approved)
- **Goal:** optional help with wording.
- **Tasks:** 7.1 provider interface and one provider. 7.2 button and fallback.
- **Modules:** `services/ai.py`, `services/drafts.py`
- **Needs:** phase 5
- **Database/API:** `/reviews/{id}/draft`
- **Tests:** no personal fields sent, timeout, bad output, hostile imported text
- **Done when:** the app behaves the same with AI off

## Phase 8: Hardening and release 1.0
- **Goal:** ready for a stranger to try.
- **Tasks:** 8.1 security audit. 8.2 accessibility pass. 8.3 README, screenshots, license. 8.4 final audit.
- **Needs:** phases 1 to 6, and 7 if approved
- **Tests:** full suite on a fresh clone
- **Done when:** the final audit verdict is READY

## Phase 9: Background worker and email reminders
- **Goal:** slow and scheduled work runs safely.
- **Tasks:** 9.1 jobs table and worker. 9.2 email sending with a local mail viewer. 9.3 reminder schedule.
- **Modules:** `jobs/`, `services/email.py`
- **Needs:** release 1.0
- **Database/API:** jobs, emails; `/jobs/{id}`
- **Tests:** restart during a job, two workers, no repeated email, no access details in emails
- **Done when:** a campaign sends each reminder once

## Phase 10: Company sign-in
- **Goal:** users sign in with Okta or Entra ID.
- **Tasks:** 10.1 encrypted secrets. 10.2 invitations. 10.3 OpenID Connect flow. 10.4 required mode and emergency admin.
- **Modules:** `security/`, `routes/settings.py`
- **Needs:** phase 9
- **Database/API:** identity_providers, invitations; `/sso/*`, `/invite/{token}`, `/settings`
- **Tests:** wrong state, nonce, issuer or audience; reused invitation; same email from another provider
- **Done when:** sign-in works against one real test provider

## Phase 11: Delegation
- **Goal:** reviews don't stall when someone is away.
- **Tasks:** 11.1 create and end a delegation. 11.2 delegate queue and history.
- **Modules:** `services/delegations.py`
- **Needs:** phase 9
- **Database/API:** delegations
- **Tests:** own access, onward delegation, expiry, other organisation
- **Done when:** history shows both people

## Phase 12: Live connectors, read only
- **Goal:** snapshots from real systems.
- **Tasks:** 12.1 interface, simulated service and connector screens. 12.2 Okta. 12.3 Entra ID. 12.4 AWS. 12.5 unknown data handling.
- **Modules:** `connectors/`, `routes/connectors.py`
- **Needs:** phase 10 for encrypted secrets, and your test accounts
- **Database/API:** connectors, protected_access; `/connectors`
- **Tests:** paging, rate limits, expired credential, partial failure saves nothing
- **Done when:** each system has produced a snapshot from a test account

## Phase 13: Automatic removal
- **Goal:** revoked access is really gone, and provably so.
- **Tasks:** 13.1 batch and preview. 13.2 confirm mode for one connector. 13.3 the other two. 13.4 automatic mode and limit. 13.5 results in the evidence pack.
- **Modules:** `services/removals.py`, `jobs/remove_grant.py`
- **Needs:** phase 12
- **Database/API:** removals; removal routes
- **Tests:** every blocking condition, timeout after success, changed batch, protected account
- **Done when:** a removal is confirmed in each test account

## Phase 14: AI risk scoring
- **Goal:** useful advice that is measured, not assumed.
- **Tasks:** 14.1 scoring job and checks. 14.2 display and optional sort. 14.3 evaluation against planted cases.
- **Modules:** `services/scores.py`, `evaluation/`
- **Needs:** phases 7 and 9
- **Database/API:** ai_scores; `/campaigns/{id}/scores`
- **Tests:** no personal fields sent, invalid replies, hostile text, scores change nothing else
- **Done when:** the measured result is published in the README

## Phase 15: Release 2.0
- **Goal:** the full product is ready to show.
- **Tasks:** 15.1 security audit, with most attention on removals and organisation separation. 15.2 accessibility. 15.3 README, screenshots and setup guides. 15.4 final audit.
- **Needs:** phases 9 to 14
- **Tests:** full suite on a fresh clone
- **Done when:** the final audit verdict is READY

## Recommended first task

**1.1:** create the project with its lock file, linting, type checks and one passing test.

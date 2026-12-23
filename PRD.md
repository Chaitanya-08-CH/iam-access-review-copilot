# IAM Access Review Copilot: Product Requirements

Status: draft for approval. This file is the source of truth for the coding agent.

## 1. Problem

Companies must check regularly that people still need the access they have. In practice a manager receives a spreadsheet with hundreds of rows, has no context, and approves everything. Leavers keep accounts, admin rights go unused, and auditors get weak evidence.

## 2. Value proposition

The tool reads access from CSV files or directly from Okta, Microsoft Entra ID and AWS, flags risky access with clear rules, and gives each reviewer a short list with the evidence beside every row. A person makes every decision. Approved removals can then be carried out automatically, and the result is an evidence pack an auditor can verify.

## 3. Target users

| User | Need |
|---|---|
| IAM admin | Run a review without building spreadsheets by hand |
| Reviewer (people manager) | Decide quickly, with enough context to say no |
| Auditor | See who decided what, when and why, and trust that it was not edited |

## 4. Core journeys

1. **Run a review.** The admin imports a snapshot, checks the findings, launches a campaign, follows progress and closes it.
2. **Review access.** The reviewer signs in, opens the queue, reads the evidence, and chooses keep or revoke with a reason.
3. **Verify.** The auditor opens a closed campaign, checks the audit log and downloads the evidence pack.
4. **Connect.** The admin connects Okta, Entra ID or AWS, tests the connection and creates a snapshot from live data.
5. **Remove.** After the campaign closes, the tool removes the access that reviewers revoked and records each result.

## 5. User stories

- US1: As an admin, I can import three CSV files and see exactly which rows were rejected and why.
- US2: As an admin, I can see findings grouped by rule and severity before launching anything.
- US3: As an admin, I can launch a campaign for chosen applications with a due date.
- US4: As a reviewer, I see only the items assigned to me, riskiest first.
- US5: As a reviewer, I must give a reason when I revoke, or when I keep flagged access.
- US6: As a reviewer, I can ask for a draft reason and edit it before saving.
- US7: As an admin, I can export the revoke list for the team that removes access.
- US8: As an auditor, I can export the evidence and check that the audit log is intact.
- US9: As an admin, I can build a snapshot from connected systems instead of files.
- US10: As an admin, I can preview exactly what will be removed before it happens.
- US11: As a reviewer, I get an email when I have reviews and before they are due.
- US12: As a user, I can sign in with my company account.
- US13: As a reviewer, I can hand my reviews to a colleague while I am away.
- US14: As an admin, I see only my own organisation's data.
- US15: As a reviewer, I can see an AI risk score with its reasons, clearly marked as advice.

## 6. Functional requirements

### Import
- FR1: Accept `identities.csv`, `accounts.csv` and `grants.csv` as one snapshot.
- FR2: Validate headers, required values, dates and references. Any error rejects the whole snapshot and lists each bad row.
- FR3: A saved snapshot is read-only, whether it came from files or connectors.

### Findings
- FR4: Run these rules on every snapshot. Each finding stores the facts that triggered it.

| Rule | Trigger | Severity |
|---|---|---|
| LEAVER_ACTIVE | Identity is terminated and the account is enabled | Critical |
| PRIV_NO_MFA | Enabled account has a privileged grant and MFA is off | Critical |
| SOD_CONFLICT | Identity holds two entitlements listed as conflicting | High |
| ORPHAN_ACCOUNT | Enabled account has no matching identity | High |
| REVOKED_STILL_PRESENT | Grant was revoked in an earlier closed campaign but is in this snapshot | High |
| DORMANT_ACCESS | Enabled account has not signed in for 90 days or more, or has never signed in and is over 90 days old | Medium |

### Campaigns and decisions
- FR5: A campaign covers one snapshot, one or more applications, and either all grants or only flagged and privileged grants.
- FR6: Each item goes to the identity's manager. If there is no manager, the manager has no user account, or the manager would review their own access, it goes to the fallback reviewer chosen at launch. The fallback reviewer cannot be assigned their own access; launch is blocked with a message instead.
  Imported identities are matched to user accounts by email, ignoring case.
- FR7: A decision is `keep` or `revoke`. A reason of 10 to 500 characters is required for every revoke and for keeping a flagged item.
- FR8: A decision can be changed until the campaign closes. Earlier decisions stay in the history.
- FR9: A campaign can close only when every item has a decision. Closing is final.

### Draft reasons
- FR10: Every flagged item has a rule-based suggestion and a template draft reason built from its facts. It suggests revoke for leavers, orphaned accounts, dormant access and access that was already revoked. For missing MFA and conflicts it gives no suggestion, because the right answer depends on context.
- FR11: If an AI provider is configured, the reviewer can request an AI-written draft. The draft is labelled, never saved without the reviewer pressing Save, and never changes the suggestion or severity.

### Evidence
- FR12: Record sign-ins, imports, syncs, launches, decisions, delegations, closures, removals, setting changes and exports in an append-only, hash-chained audit log, one chain per organisation.
- FR12a: Users can change their own password after entering the current one. This ends their other sessions.
- FR13: Export a ZIP with decisions, findings, the revoke list, removal results, the audit events and a manifest of SHA-256 hashes.

### Live connectors
- FR14: Connect to Okta, Microsoft Entra ID and AWS. Reading uses credentials that cannot change anything.
- FR15: A snapshot has one source of people (CSV, Okta or Entra ID) and one or more sources of accounts.
- FR16: What counts as a grant: Okta group memberships and admin roles; Entra ID group memberships and directory roles; AWS IAM user group memberships and directly attached policies. The admin marks which entitlements are privileged; built-in admin roles are marked by default.
- FR17: AWS accounts are matched to people by an `employee_id` tag, then by an `email` tag. An account with no match is orphaned.
- FR18: If a system does not provide MFA or last sign-in data, it is stored as unknown. The matching rule is skipped and the snapshot says so. Unknown is never treated as safe or risky.
- FR19: A sync that fails part-way saves no snapshot.

### Automatic removal
- FR20: Each connector has a removal mode: Off (default), Confirm (an admin previews and confirms the batch) or Automatic (runs when a campaign closes).
- FR21: Only grants with a final revoke decision in a closed campaign can be removed. Rules, suggestions and AI scores can never start a removal.
- FR22: Removal takes away the single reviewed grant. It never deletes or disables an account.
- FR23: Accounts and entitlements on the protected list are never removed. The connector's own account is always protected. Skipped items are reported for manual work.
- FR24: Before each removal, check that the grant still exists. Afterwards, check that it is gone. Record the result as removed, already gone, protected or failed.
- FR25: A batch above the organisation's limit (default 25) always needs confirmation, even in Automatic mode.
- FR26: Grants from CSV files stay on the revoke list for manual work.

### Email reminders
- FR27: Send reviewers an email at launch, 3 days before the due date, on the due date, and then weekly while items are open. Send at most one email per campaign per reviewer per day.
- FR28: Emails show the number of open items, the due date and a link. They never name people, accounts or entitlements.

### Single sign-on
- FR29: Each organisation can connect one OpenID Connect provider, such as Okta or Entra ID.
- FR30: An admin creates the user first. The user links their company account once, through an invitation link that works one time and expires after 72 hours.
- FR31: An admin can require single sign-on. One emergency admin keeps password sign-in, and each use is audited.

### Delegation
- FR32: A reviewer can delegate their items in a campaign to another active reviewer or admin in the same organisation, with an end date. Admins can do this for them.
- FR33: A delegate cannot decide on their own access and cannot delegate further. Those items stay with the original reviewer.
- FR34: The history shows both the delegate who decided and the original reviewer.

### Multiple organisations
- FR35: Every user and record belongs to exactly one organisation. No screen, export, email or job crosses that line.
- FR36: Organisations are created with a command by whoever runs the installation. There is no public sign-up.

### AI risk scoring
- FR37: If an AI provider is configured, an admin can request scores for a campaign. Each flagged or privileged item gets a score from 0 to 100 and up to three reasons based only on its facts.
- FR38: Scores are marked "AI advice". They never change a finding, severity, suggestion, decision or removal. The queue stays in rule order unless the reviewer chooses to sort by score.
- FR39: A failed or invalid score is shown as "No score", never as zero.
- FR40: The repository includes an evaluation that compares scores with the planted cases and publishes the measured result, good or bad.

## 7. Non-functional requirements

- NFR1: Import and analyse 5,000 grants in under 10 seconds on a laptop.
- NFR2: Pages respond in under 500 ms with that data, excluding AI and connector work, which runs in the background.
- NFR3: The demo runs with one command and no cloud account. Connectors need a test account in each system.
- NFR4: Meets WCAG 2.2 AA on every screen.
- NFR5: Works fully with AI, connectors, email and single sign-on turned off.
- NFR6: Background work survives a restart and never repeats a finished removal or email.

## 8. Screens

Sign in; Snapshots (list, import, detail with findings); Campaigns (list, launch, progress); My reviews (queue, item, delegate); Removals (preview, results); Connectors; Settings (sign-in, email, removal limits); Audit log; Users.

## 9. Roles and permissions

| Action | Admin | Reviewer | Auditor |
|---|---|---|---|
| Import snapshots, view findings | Yes | No | View only |
| Launch and close campaigns | Yes | No | No |
| Decide on assigned items | If assigned | If assigned | No |
| View campaign results | Yes | Own items | Yes |
| View audit log, export evidence | Yes | No | Yes |
| Manage users, connectors and settings | Yes | No | No |
| Request AI scores | Yes | No | No |
| Delegate reviews | For anyone | Own items | No |
| Confirm removals | Yes | No | No |
| View removal results | Yes | No | Yes |

All permissions apply inside the user's own organisation only.

## 10. Data requirements

Identity: employee ID, name, email, department, status, manager. Account: application, username, enabled, MFA, created date, last sign-in. Grant: entitlement and whether it is privileged. Also: organisations, connectors, delegations, removals, emails sent and AI scores. The repository contains synthetic data only.

## 11. Integrations

- Okta, Microsoft Entra ID and AWS IAM, each optional.
- Any OpenID Connect provider for sign-in, optional.
- Any SMTP server for email, optional. The demo includes a local mail viewer.
- One AI provider for drafts and scores, off by default.

## 12. Loading, empty and error states

| Screen | Loading | Empty | Error |
|---|---|---|---|
| Import | Button shows "Importing", form disabled | Explains the three files and links to samples | Table of row, column and problem |
| Findings | Server-rendered | "No findings in this snapshot" | Standard error page with a reference ID |
| My reviews | Server-rendered | "Nothing waiting for you" | Save fails: typed reason is kept, message shown |
| Connector test and sync | "Checking" or "Reading accounts" with a count | "No systems connected" and Add connector | Which system failed, why, and what to check |
| Removals | Progress count | "Nothing to remove" | Each failed item with its reason and Try again |
| AI scores | "Scoring 12 of 80" | "No scores yet" | "No score" on the item |
| Company sign-in | Redirect | Not applicable | Plain message and a way back to sign-in |
| AI draft | "Writing a draft" beside the button | Template draft remains | "Draft not available. The standard text is still here." |

## 13. Scope and releases

Everything in sections 6 to 12 is in scope, along with a synthetic data generator, seeded demo users and automated tests. It ships in two releases, so there is something finished to show early.

| Release | Contents |
|---|---|
| 1.0 | CSV import, findings, campaigns, evidence, optional AI drafts. Organisations are built in from the first table, because adding them later would mean reworking everything |
| 2.0 | Single sign-on, email reminders, delegation, live connectors, automatic removal, AI risk scoring |

## 14. Out of scope

Connectors other than the three named; SAML and SCIM; disabling or deleting accounts; access requests; public sign-up and billing; a mobile app; AI that makes or changes a decision.

## 15. Success criteria

- The generator plants a known number of cases for each of the six rules. The tests find every planted case and raise nothing on clean identities.
- A new user can clone, start and complete a small campaign in under 5 minutes.
- Changing any stored audit event makes verification fail.
- Every permission in section 9 has a passing allow test and deny test.
- A test user in one organisation cannot reach any record of another, through any route, export or job.
- Each connector completes a read and a removal against a real test account, as well as passing automated tests against a simulated service.
- No test can cause a removal without a final revoke decision.

## 16. Assumptions

- A1: Managers are the right first reviewers.
- A2: 90 days is a reasonable dormancy limit. It is one configuration value.
- A3: A few organisations with up to 5,000 grants each is enough for a portfolio project.
- A4: You can create free test accounts for Okta, Entra ID and AWS. Entra ID may need a paid or trial licence for last sign-in data; without it, FR18 applies.

## 17. Decisions needing approval

| # | Decision | Recommended |
|---|---|---|
| D1 | Ship the seven added features as release 2.0, after a working 1.0? | Yes |
| D2 | Include AI drafts and risk scores? | Yes, off by default |
| D3 | License | MIT |
| D4 | Public hosted demo? | No, local demo and screenshots first |
| D5 | Default removal mode | Off; Confirm is recommended, Automatic is a deliberate choice |
| D6 | Connector order | Okta, Entra ID, then AWS |

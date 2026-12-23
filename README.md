# IAM Access Review Copilot

Finds stale and excessive access, then helps managers decide what to remove. A person makes every decision.

![A list of six checks with how many problems each one found](docs/findings.png)

Companies must confirm regularly that people still need the access they have. This app takes a list of who can use what, points out the risky parts and asks each manager to keep or revoke it. At the end there is a list of what to remove and proof of who decided what, and why.

**Status: release 1.0.** Everything below works. Company sign-in, email reminders, connections to Okta, Entra ID and AWS, and automatic removal are planned for 2.0. Until then you import CSV files, and someone removes the access by hand. See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## What it does

- **Import:** three CSV files with people, accounts and grants. If any row is wrong, nothing is saved and every problem is listed.
- **Six checks:** leavers with working accounts, powerful access without MFA, accounts nobody owns, unused accounts, conflicting access, and access that was revoked but is still there. Each finding shows its evidence.
- **Reviews:** managers review their own team, a person you choose reviews the rest, and nobody is assigned their own access. The app suggests, but only a person decides.
- **Evidence pack:** decisions, findings, revoke list and audit events, with a hash of each file that shows if it was changed.
- **Audit log:** each event contains the hash of the one before it, so a changed event is noticed.
- **Separate organisations:** the database itself refuses to show one organisation's data to another.

| Deciding on one item | A closed campaign |
|---|---|
| ![Evidence on the left, and keep or revoke with a reason on the right](docs/review.png) | ![Results of a campaign, with buttons to download the evidence pack and revoke list](docs/campaign.png) |

## How it is built

Python, FastAPI and PostgreSQL, with pages rendered on the server and very little JavaScript. The checks are plain functions without database access. The tests compare them with a list of problems planted in the sample data: all are found, and nothing else is flagged. They also ask for one organisation's records as a user of another, and check every page for accessibility.

## Try it

You need Docker, Make and OpenSSL.

```bash
make demo
```

It prints the passwords of six demo users in two organisations, once. Open http://localhost:8000 and sign in with one. To try a full review, sign in as the admin, open the sample snapshot and launch a campaign for one application. Then sign in as the reviewer of the same organisation in another browser and decide on their items.

`make stop` stops it, and `make reset` also deletes the demo data. Use `make reset` after updating the code too, because older snapshots are not checked again by new rules.

## Optional AI drafts

The app works fully without AI, and AI is off unless you turn it on. To let reviewers ask for a draft reason, set these three values in `.env` and run `make demo` again:

```bash
AI_PROVIDER=anthropic
AI_MODEL=claude-opus-5-6
AI_API_KEY=your-key
```

Each draft costs a little on your account with the provider, which may keep requests for a while (30 days for this model). It gets the finding, application, entitlement, dates and flags, but no names, emails, usernames or employee IDs. A draft never changes a finding or a suggestion, and nothing is saved until the reviewer does it. The automated tests use a pretend provider, so they never call the real service.

## Develop

You need [uv](https://docs.astral.sh/uv/), which also installs Python if needed.

```bash
make setup
uv run playwright install chromium
make check
docker run --rm -d --name access-review-test -p 5433:5432 -e POSTGRES_PASSWORD=throwaway postgres:17
export TEST_DATABASE_URL=postgresql+psycopg://postgres:throwaway@localhost:5433/postgres
make test
```

The tests create their own database and accounts on that server, and remove them afterwards. Some use a real browser: they run a full campaign, make a decision with only the keyboard, and check every page with axe at 1280 and 320 pixels wide. To use a Chromium that is already installed, skip the `playwright install` line and set `BROWSER_PATH`.

## Known limits

- It is made to run as a demo on your computer. Read [ARCHITECTURE.md](ARCHITECTURE.md) section 12 before you put it on a server.
- If a reviewer leaves during a campaign, an admin can't pass their items to someone else yet, and the campaign can't close until they are decided.
- An admin can't reset a forgotten password. Users can change a password they know.
- Five wrong passwords block sign-in for that email address for 15 minutes, so someone else can lock a user out for that time.

## Sample data

The demo company is invented. `uv run python -m sample_data.generate` writes its three import files to `app/static/samples/`, and the list of planted problems to `sample_data/truth.json`. The same seed always gives the same files.

## Documents

[Product](PRD.md), [design](DESIGN.md), [architecture](ARCHITECTURE.md), [database](DATABASE.md), [API](API.md), [coding rules](AGENTS.md) and [plan](IMPLEMENTATION_PLAN.md).

## License

[MIT](LICENSE)

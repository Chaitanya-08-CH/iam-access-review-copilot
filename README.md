# IAM Access Review Copilot

Finds stale and excessive access, then helps managers decide what to remove. A person makes every decision.

**Status: early development.** Phases 1 to 7 of 15 are done: sign-in, roles, user management, separate organisations, a tamper-evident audit log, CSV import, six checks for risky access, review campaigns from launch to closing, an evidence pack that shows if a file was changed, and optional AI drafts, which are off by default. See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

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

## Sample data

The demo company is invented. `uv run python -m sample_data.generate` writes its three import files to `app/static/samples/`, and the list of planted problems to `sample_data/truth.json`. The same seed always gives the same files.

## Documents

[Product](PRD.md), [design](DESIGN.md), [architecture](ARCHITECTURE.md), [database](DATABASE.md), [API](API.md), [coding rules](AGENTS.md) and [plan](IMPLEMENTATION_PLAN.md).

## License

[MIT](LICENSE)

# IAM Access Review Copilot

Finds stale and excessive access, then helps managers decide what to remove. A person makes every decision.

**Status: early development.** Phase 1 of 15 is done: the app starts, checks its database and shows its base pages. Reviews are not built yet. See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Try it

You need Docker, Make and OpenSSL.

```bash
make demo
```

Open http://localhost:8000. `make stop` stops it, and `make reset` also deletes the demo data.

## Develop

You need [uv](https://docs.astral.sh/uv/), which also installs Python if needed.

```bash
make setup
make check
docker run --rm -d --name access-review-test -p 5433:5432 -e POSTGRES_PASSWORD=throwaway postgres:17
export TEST_DATABASE_URL=postgresql+psycopg://postgres:throwaway@localhost:5433/postgres
make test
```

## Documents

[Product](PRD.md), [design](DESIGN.md), [architecture](ARCHITECTURE.md), [database](DATABASE.md), [API](API.md), [coding rules](AGENTS.md) and [plan](IMPLEMENTATION_PLAN.md).

## License

[MIT](LICENSE)

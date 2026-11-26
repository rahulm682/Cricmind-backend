# CricMind backend

Django + DRF API for the CricMind IPL analytics assistant: ball-by-ball data in Postgres, a
text-to-SQL LangChain agent (Groq) with pgvector RAG and a semantic answer cache (Gemini embeddings),
live scores (CricAPI) and news (GNews).

## Local development

```bash
cp .env.example .env          # fill in keys; set DEBUG=True
docker compose up --build     # API on http://localhost:8000, Swagger on /api/docs/
docker compose exec web python manage.py migrate
docker compose exec web python manage.py ingest_cricsheet jsons/ipl_json
docker compose exec web python manage.py seed_sql_examples      # RAG examples (needs GEMINI_API_KEY)
docker compose exec web python manage.py test
```

## Production checklist

1. **Environment** – copy every variable from `.env.example`. Required in production:
   `SECRET_KEY`, `DATABASE_URL`, `CORS_ALLOWED_ORIGINS`, `ALLOWED_HOSTS`, `GROQ_API_KEY`,
   `GEMINI_API_KEY`, and `AGENT_DATABASE_URL`. `REDIS_URL` is strongly recommended
   (shared throttling + caching across workers/restarts).
2. **Read-only AI role** – the agent executes LLM-written SQL, so it must not use the main DB user.
   Set `AGENT_DB_PASSWORD` (≥ 16 chars) and the container entrypoint runs
   `manage.py setup_agent_role` on every boot (it re-grants after migrations recreate the views).
   Then set `AGENT_DATABASE_URL=postgresql://cricmind_agent:<password>@<host>:5432/<db>`.
   If your DB user can't create roles, run `python manage.py setup_agent_role --print-sql` and
   execute the output as a DB admin. Without `AGENT_DATABASE_URL` the AI endpoint returns 503 by design.
3. **Scheduled jobs** (Render Cron Jobs or similar):

   | Job | Command | Schedule |
   |---|---|---|
   | Semantic cache cleanup | `python manage.py cleanup_cache` | daily |
   | Expired JWT cleanup | `python manage.py flushexpiredtokens` | daily |
   | New-match ingestion | `python manage.py ingest_cricsheet <dir>` | after each match day |

4. **Health checks** – point your platform at `GET /health/` (liveness) and `GET /ready/` (DB check).
5. **Multiple instances** – set `RUN_MIGRATIONS=0` and run `python manage.py migrate` as a release step.
6. **Monitoring** – set `SENTRY_DSN`. Logs are JSON with a per-request `request_id`
   (also returned as the `X-Request-ID` header) when `DEBUG` is off.

## Operations

| Task | Command |
|---|---|
| Ingest matches (exit code ≠ 0 if any file failed) | `manage.py ingest_cricsheet <file-or-dir> [--skip-refresh] [--fail-fast]` |
| Re-seed RAG examples (upsert, no downtime) | `manage.py seed_sql_examples` |
| Verify every RAG example still runs after a schema change | `manage.py validate_sql_examples` |
| Block a bad cached answer | Admin → Semantic caches → "Block selected answers" (or user thumbs-down) |
| Tune cost protection | `AI_GLOBAL_DAILY_LIMIT`, DRF rates in `config/settings.py` (`DEFAULT_THROTTLE_RATES`) |

## API (also at `/api/docs/` when `ENABLE_API_DOCS=True`)

Served at both `/api/v1/cricket/…` (preferred) and the legacy `/api/cricket/…`.

| Endpoint | Auth | Notes |
|---|---|---|
| `POST auth/register/` `auth/login/` `auth/refresh/` `auth/logout/` | public | refresh tokens rotate; logout blacklists |
| `GET/DELETE auth/me/` | JWT | delete requires password |
| `POST ask-ai/` | JWT | 6/min and 100/day per user; `{question, history[]}` |
| `POST ask-ai/feedback/` | JWT | `{cache_id, helpful}` – thumbs-down stops serving that cached answer |
| `GET/POST/DELETE chats/` | JWT | paginated (`limit`, `offset`, `X-Total-Count`) |
| `GET news/` `player/` `player-search/` `live-matches/` | public | cached + rate limited |
| `GET /health/` `/ready/` | public | ops |

Errors always look like `{"error": "<message>", ...}`; throttled requests add `retry_after` (seconds).

## Tests & CI

`python manage.py test` needs Postgres with the pgvector extension (see `docker-compose.yml`).
GitHub Actions (`.github/workflows/ci.yml`) runs ruff, `manage.py check`, a missing-migration check,
the test suite and a Docker build on every push.

## Dependencies

`requirements.in` lists direct dependencies; `requirements.txt` is the pinned lock.
Regenerate with `pip-compile requirements.in -o requirements.txt` after upgrading.

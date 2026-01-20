## Sport Object Parser

API-only backend exposing existing sports objects and accommodations, with enrichment via AI (Step 1).

### Overview
- API-only service that normalizes legacy sports objects and accommodations.
- One-off ETL import from a legacy API, plus enrichment via AI.
- Token auth + rate limiting with unified error responses.

### Key features
- ETL import with validation, mapping, and audit-friendly raw JSON storage.
- Enrichment pipeline for contacts (AI).
- DRF + OpenAPI docs at `/docs`.

### Tech stack
- Python 3.12, Django, Django REST Framework
- Postgres, Redis
- OpenAI-compatible AI

### Demo (local)
- Start the stack, then open `http://localhost:8000/docs`.
- Example:
```
curl -H "Authorization: Token <API_TOKEN>" http://localhost:8000/api/sport-objects
```

### Project status
This is a portfolio project and is not accepting external contributions.

### Requirements
- Docker Desktop (or Docker Engine) + Docker Compose

### 1) Configure environment
Create a local `.env` file with the required variables (see below).

Key variables used during dev:
- `API_TOKEN`: shared token for requests (`Authorization: Token <key>`)
- `DB_URL`, `REDIS_URL`: dev defaults point to local compose services
- `SECRET_KEY`, `ALLOWED_HOSTS`: required in non-dev environments
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`: required by prod compose

Minimal `.env` example:
```
APP_ENV=dev
SECRET_KEY=change-me
API_TOKEN=change-me
DB_URL=postgresql+psycopg://postgres:postgres@db:5432/sport_objects
REDIS_URL=redis://redis:6379/0
POSTGRES_DB=sport_objects
POSTGRES_USER=postgres
POSTGRES_PASSWORD=change-me
ALLOWED_HOSTS=localhost,127.0.0.1
```

### 2) Start the stack (Docker)

```bash
docker compose -f ops/docker-compose.dev.yml up --build
# or run detached
docker compose -f ops/docker-compose.dev.yml up --build -d
```

Once started:
- Health: `http://localhost:8000/health`
- Docs (Swagger UI): `http://localhost:8000/docs`

### 3) Auth header for API calls
All endpoints require token auth in Step 1.

```
Authorization: Token <API_TOKEN>
```

### Common developer commands

Run these inside the web container or with Poetry on your host if you prefer a local venv.

```bash
# into container shell (when running in foreground)
docker compose -f ops/docker-compose.dev.yml exec web bash

# run migrations (container)
python manage.py migrate

# run tests (container)
pytest -q

# logs
docker compose -f ops/docker-compose.dev.yml logs -f web
```

If running without Docker:
```bash
poetry install
poetry run python manage.py migrate
poetry run python manage.py runserver 0.0.0.0:8000
```

### Project structure

```
src/
  core/                # settings, urls, middleware, auth (token), rate_limit, errors
  interfaces/http/     # routers, DTOs/serializers, pagination, filters
  domain/
    sports/
    accommodations/
  integrations/
    customer/          # etl_client.py, mapper.py, etl_run.py (one-off)
    rapidapi/          # client.py, mappers.py, cache.py, tests
    ai/                # client.py, prompts.py, validators.py, tests
  db/                  # migrations
ops/
  docker-compose.dev.yml
tests/
```

### Useful URLs
- Health: `http://localhost:8000/health`
- OpenAPI schema: `http://localhost:8000/schema`
- Swagger UI: `http://localhost:8000/docs`

### Troubleshooting
- Port 8000 already in use: stop the process bound to 8000 or edit `docker-compose.dev.yml` ports.
- Docs page error: ensure `INSTALLED_APPS` include `django.contrib.auth`, `sessions`, and restart the web service.
- Database connection errors: confirm containers are healthy and `DB_URL`/`POSTGRES_*` match compose defaults.
- Windows paths with spaces: already supported; compose mounts use relative paths from `ops/` to project root.

## API Usage Guide (Customer Integration)

### Authentication
All API endpoints require token authentication via the `Authorization` header:

```
Authorization: Token <your-api-token>
```

**Important**: Use `Token ` (with space) not `Bearer `.

### Rate Limits
- **Limit**: 60 requests per minute per token/IP
- **Headers**: Rate limit info returned in response headers
- **Exceeded**: Returns `429 Too Many Requests` with JSON error
- **Scope**: Per token (if provided) or per IP address

### Error Format
All errors follow a unified JSON schema:

```json
{
  "code": "ErrorType",
  "message": "Human readable error message",
  "details": { /* optional additional context */ },
  "correlation_id": "uuid-for-tracking"
}
```

### Common Error Codes
- `Unauthorized` (401): Missing or invalid token
- `RateLimited` (429): Too many requests
- `NotFound` (404): Resource not found
- `ValidationError` (400): Invalid request data

### Request Tracking
- Include `X-Request-ID` header for request correlation
- Response includes same `X-Request-ID` for tracking

## ETL Import (One-off Legacy Data Import)

Import data from the legacy Sport Objects API. **Run these commands inside the Docker container:**

### Development (local Docker)
```bash
# Test connection and see data structure (dry run)
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --max-objects 5 --dry-run --save-id-list

# Import first 100 objects with 1 second delay
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --max-objects 100 --delay 1.0 --save-id-list

# Import next 100 objects (skip first 100)
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --max-objects 100 --offset 100 --delay 1.0

# Full import (all ~5000 objects) with 0.5s delay
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --delay 0.5 --save-id-list

# Re-run only specific legacy IDs
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --only-ids "8489, 8490 8491;8492" --delay 0.5

# Re-run from a file of IDs (JSON array or newline/space separated)
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --only-ids-file /app/ids_to_retry.json --delay 0.5

# Save failed IDs for easy retry later
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --max-objects 1000 --save-failed-ids /app/failed_ids.json
# Then
docker compose -f ops/docker-compose.dev.yml exec web python manage.py etl_import --only-ids-file /app/failed_ids.json --delay 0.5
```

### Production (server)
```bash
# Test connection and see data structure (dry run)
docker exec api python manage.py etl_import --max-objects 5 --dry-run --save-id-list

# Import first 100 objects with 1 second delay
docker exec api python manage.py etl_import --max-objects 100 --delay 1.0 --save-id-list

# Import next 100 objects (skip first 100)
docker exec api python manage.py etl_import --max-objects 100 --offset 100 --delay 1.0

# Full import (all ~5000 objects) with 0.5s delay
docker exec api python manage.py etl_import --delay 0.5 --save-id-list

# Resume from saved ID list
docker exec api python manage.py etl_import --id-list-file /tmp/legacy_object_ids.json

# Import with custom batch size
docker exec api python manage.py etl_import --batch-size 25 --delay 0.8

# Re-run only specific legacy IDs
docker exec api python manage.py etl_import --only-ids "8489, 8490 8491;8492" --delay 0.5

# Re-run from a file of IDs (JSON array or newline/space separated)
docker exec api python manage.py etl_import --only-ids-file /app/ids_to_retry.json --delay 0.5

# Save failed IDs for easy retry later
docker exec api python manage.py etl_import --max-objects 1000 --save-failed-ids /app/failed_ids.json
# Then
docker exec api python manage.py etl_import --only-ids-file /app/failed_ids.json --delay 0.5
```

### Other useful commands
```bash
# Check Django status
docker exec api python manage.py check

# View migrations status
docker exec api python manage.py showmigrations

# Django shell for debugging
docker exec api python manage.py shell
```

**ETL Features:**
- Fetches full object list from `https://sport-objects.example/dbsync?list`
- Imports individual objects from `?id={id}` endpoint
- Automatically fetches linked accommodations from `?idhotel={id}` endpoint
- Rate limiting to prevent API overload (configurable delay)
- Saves ID list for reuse and resumption
- Selective re-runs via `--only-ids` / `--only-ids-file`
- Saves failed IDs with `--save-failed-ids` for quick retries
- Maps legacy data to normalized schema
- Creates all related records (addresses, sports, contacts, infrastructure)
- Conflict-safe slug generation to avoid unique constraint collisions

**Data Mapped:**
- Sport objects with Olympic/Non-Olympic/Paralympic sports
- Contact managers from MIGX JSON data
- Infrastructure details and lodging links
- Coordinates from Google Maps URLs
- Linked accommodations automatically imported

### Backfill missing accommodations (from already imported legacy data)

Sometimes legacy hotel endpoints were empty during the first import and get fixed later. Use this command to backfill only the missing accommodations referenced in already imported legacy objects:

```bash
# Development
docker compose -f ops/docker-compose.dev.yml exec web python manage.py backfill_accommodations --delay 0.5

# Production
docker exec api python manage.py backfill_accommodations --delay 0.5

# Limit to particular legacy objects (comma/space/semicolon-separated)
docker exec api python manage.py backfill_accommodations --legacy-ids "5563, 6001 6020;7002" --delay 0.5

# Dry run (report only, no DB writes)
docker exec api python manage.py backfill_accommodations --dry-run --delay 0.2
```

The command scans `LegacyObject.raw['Lodging objects']`, collects referenced hotel IDs, filters out the ones already present in the `accommodations` table, and fetches/creates only the missing ones. No sport objects are reprocessed.

### AI enrichment (list targets for AI)

Use this command to list objects that currently have no AI-sourced contacts. For now it only prints the `legacy_id` and a running count; in the next steps it will perform enrichment.

```bash
# Development
docker compose -f ops/docker-compose.dev.yml exec web python manage.py enrich_ai --max-objects 100 --delay 0.1

# Production
docker exec api python manage.py enrich_ai --max-objects 100 --delay 0.1

# Associate with an existing run (optional)
docker exec api python manage.py enrich_ai --run-id <run_uuid> --max-objects 50
```

Arguments:
- `--max-objects` (int): maximum objects to list (default 100)
- `--delay` (float): seconds to sleep between items (default 0.0)
- `--run-id` (uuid): existing `EnrichmentRun.id` to associate (optional; currently informational)

### AI enrichment for accommodations

Enrich accommodations with AI-sourced contacts (multi-contact support via `AccommodationContact`). Flags are identical to the objects command.

Development (Docker):

```bash
docker compose -f ops/docker-compose.dev.yml exec ops-web-1 python manage.py enrich_ai_accommodations --max-objects 50 --delay 0.2

# Associate with an existing run (optional)
docker compose -f ops/docker-compose.dev.yml exec ops-web-1 python manage.py enrich_ai_accommodations --run-id <run_uuid> --max-objects 25 --delay 0.1
```

Production (server):

```bash
docker exec api python manage.py enrich_ai_accommodations --max-objects 50 --delay 0.2
docker exec api python manage.py enrich_ai_accommodations --run-id <run_uuid> --max-objects 25 --delay 0.1
```

Notes:
- Budget guard: set `AI_DAILY_BUDGET_USD` to cap daily LLM spend; the command stops early if the cap is reached.
- Pricing (per‑1M tokens): set `AI_PRICE_PROMPT_PER_1M` and `AI_PRICE_COMPLETION_PER_1M` (falls back to per‑1K envs if unset).
- Agent selection: set `AI_MEMORY_SEARCH=1` to use memory-only agent; `0` requires web-search when supported.
- Run outputs: each run aggregates cost and writes logs to `/home/app/logs/run_<id>.json` and a markdown report to `/home/app/reports/run_<id>/report.md`.
- Monitoring: list runs at `/api/ai/runs` and inspect details at `/api/ai/logs/{run_id}`.

## Database Backups and Restore Guide

We keep local backups of the **Sport Objects** PostgreSQL database.  
There are two backup sources available on the server:

1. **Automated daily backups (cron job):**  
   Stored in `/home/app/db_backup/backup_sport_objects_YYYY-MM-DD.dump`  
   (retained for 14 days).

2. **Manual snapshot (one-off backup):**  
   Stored in `/opt/backup/backup_sport_objects_YYYY-MM-DD.dump`  
   (created right after the legacy import).

---

### How to Restore from a Backup

1. **Connect to the server**
   ```bash
   ssh app@your.server.ip
````

2. **Enter the Postgres container**

   ```bash
   docker exec -it db bash
   ```

3. **(Optional) Drop and recreate the database**

   ```bash
   psql -U postgres -c "DROP DATABASE IF EXISTS sport_objects;"
   psql -U postgres -c "CREATE DATABASE sport_objects;"
   ```

4. **Restore from a backup file**

   * From cron backup:

     ```bash
    pg_restore -U postgres -d sport_objects /var/lib/postgresql/data/backup_sport_objects_YYYY-MM-DD.dump
     ```
   * From manual snapshot:

     ```bash
    pg_restore -U postgres -d sport_objects /opt/backup/backup_sport_objects_YYYY-MM-DD.dump
     ```

   > Replace `YYYY-MM-DD` with the actual backup date.

5. **Verify the restore**

   ```bash
  psql -U postgres -d sport_objects -c "\dt"
   ```

   You should see the list of restored tables.

---

### Notes

* Backup files are created using `pg_dump -Fc` (custom format).
* Use `pg_restore` for restore; it supports schema + data and can run in parallel if needed (`-j 4`).
* Always verify a backup restore on staging before overwriting production data.

### Next steps (Step 1 scope)
- Implement token auth middleware and rate limiting ✅
- Add models/migrations for SportObject and Accommodation ✅
- Basic CI/CD ✅
- Customer ETL one-off import ✅
- RapidAPI enrichment client + caching
- AI contact finder with cost logging and budget guard ✅

### License
MIT. See `LICENSE`.



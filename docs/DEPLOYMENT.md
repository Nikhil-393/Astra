# ASTRA-X Deployment Notes

## Local development

Backend:

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Frontend:

```powershell
cd frontend
npm run dev
```

## Database migrations

Run migrations from the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
```

The baseline revision is `300e70068dce`. An empty database is migrated. An unversioned non-empty database is stamped only if ORM metadata comparison finds no differences. Startup and readiness enforce the migration head.

## SQLite

The default SQLite database is local to the API process. Back up existing database files before upgrades.

## PostgreSQL

Set `DATABASE_URL` to a PostgreSQL SQLAlchemy URL and install/run PostgreSQL plus the PostgreSQL migration environment. Live PostgreSQL execution is NOT TESTED in this environment.

## Docker

Docker configuration exists in `docker-compose.yml`, but Docker is not installed in the current validation environment. Container build and runtime behavior is NOT TESTED.

## Security

- Set unique production role bearer tokens.
- Do not put privileged credentials in Vite `VITE_*` variables.
- Use HTTPS and WSS in a deployment behind TLS termination.
- Replace static tokens and process-local rate limiting for organizational deployment.
- Keep all recovery execution simulation-only.

# ASTRA-X

**AI-Powered Spacecraft Intelligence, Fault Prediction and Autonomous Recovery System**

ASTRA-X is a research simulation. The backend provides versioned REST persistence and management APIs, four synthetic telemetry generators, offline Scikit-learn training, explicit model inference/status endpoints, Alembic-managed SQLite/PostgreSQL-compatible persistence, and run-scoped WebSocket event replay. Recovery remains safety-gated and simulation-only; ASTRA-X does not connect to spacecraft hardware.

All future recovery behavior is constrained to a virtual simulator. This project has no real spacecraft, hardware, or command-link integration. Synthetic scenario configuration must not be presented as real spacecraft operating limits.

## Repository layout

```text
frontend/                 React + TypeScript + Vite + Tailwind
backend/                  FastAPI + Pydantic + SQLAlchemy
ml/                       Training CLI and generic benchmark loader/evaluator
data/raw/                 Imported research datasets (not committed)
data/processed/           Derived datasets (not committed)
data/synthetic/           Generated simulation datasets (not committed)
models/                   Local model artifacts (not committed)
tests/                    Cross-project test resources
docs/                     Approved specification and design contracts
scripts/                  Developer utilities
docker-compose.yml        Optional local multi-service startup
```

## Requirements

- Node.js 20.19+ or 22.12+ (Node.js 24 LTS is supported)
- Python 3.11+
- PowerShell on Windows

## Start the backend independently (Windows PowerShell)

From the repository root:

```powershell
py -3 -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --app-dir backend --reload
```

The API listens at `http://localhost:8000`. OpenAPI documentation is at `http://localhost:8000/docs`; liveness and readiness are at `/api/v1/health/live` and `/api/v1/health/ready`.

The default SQLite URL creates `astra_x.db` in the API process working directory. An empty database is created from Alembic migrations during startup. An existing unversioned database is stamped only when its schema exactly matches the baseline; mismatches stop startup without schema changes. Back up existing data before starting a new version. To use PostgreSQL, set `DATABASE_URL` in `.env` to a SQLAlchemy PostgreSQL URL.

Development requests without a token are treated as the local `RESEARCHER` role. For a shared deployment, set `APP_ENV=production` and set strong, unique `RESEARCHER_API_TOKEN`, `APPROVER_API_TOKEN`, and `ADMIN_API_TOKEN` values; send the appropriate token with `Authorization: Bearer <role-token>`. Configure `SIMULATOR_API_KEY` separately for the internal telemetry ingestion route. These static tokens are a starter authentication adapter, not a substitute for an organization identity provider.

Run schema migrations explicitly from the repository root with `python -m alembic -c backend\alembic.ini upgrade head`. Startup and readiness enforce the current migration revision. The initial schema cannot be downgraded because that would remove project data. Use one API process per database: startup marks persisted `RUNNING` simulations `FAILED` with reason `PROCESS_RESTART_INTERRUPTED` and writes an audit event and `simulation.status` event; paused and queued runs are not changed.

## Implemented API resources

The documented routes are under `/api/v1`. They cover spacecraft and profile management; scenarios and run lifecycle; telemetry history and simulator-authenticated ingestion; anomaly/diagnosis/prediction queries; recovery plan/action/audit records; model registry, activation, intelligence status and inference; health; and the run-scoped WebSocket event stream. See [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for request/response definitions.

The simulator lives in `backend/app/simulator/`. Starting a run generates deterministic, seeded synthetic telemetry for configured metrics in the power, thermal, communication, and propulsion modules. Scenario fault metadata and normal/fault presets are documented in [docs/TELEMETRY_SIMULATOR.md](docs/TELEMETRY_SIMULATOR.md). It is not real NASA telemetry, a validated physical model, or a hardware interface. Recovery is restricted to the backend's whitelisted, simulation-only policy catalog, configured profile allowlist, deterministic safety checks and operator approval requirements. No recovery action sends real spacecraft commands.

The ML pipeline trains only from completed `SIMULATED_ONLY` runs, saves complete-run chronological splits, evaluation records, manifests and checksummed model artifacts, and registers models as `REGISTERED`. An administrator must activate an eligible artifact before inference. Without an active compatible model, inference returns `UNAVAILABLE` rather than a fabricated result. Outputs are experimental synthetic scores and hypotheses, not certified spacecraft failure probabilities or real fault diagnoses. See [docs/ML_DESIGN.md](docs/ML_DESIGN.md).

Train models from the repository root with the backend virtual environment active:

```powershell
python ml\train.py --future-horizon-steps 5 --random-state 42
```

Model files go to `models\`; datasets, manifests, and experiment results go to `data\processed\`. After reviewing the held-out results, an administrator can use `POST /api/v1/models/{model_version_id}/activate`; see [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for activation gates and inference contracts.

The local development default grants only the `RESEARCHER` role. To exercise administrator-only activation, set a private `ADMIN_API_TOKEN` in the repository `.env`, restart the backend, and send it as a bearer token. Do not commit the token.

Optional sequence experiments require PyTorch:

```powershell
python -m pip install -r ml\requirements-advanced.txt
python ml\train.py --include-lstm
```

The local NASA SMAP/MSL benchmark loader/evaluator is generic and offline; it does not download data, map anonymized channels to ASTRA-X subsystems, or make those models eligible for ASTRA-X inference. See the ML design doc for expected local data layout and the `ml\evaluate_nasa.py` command.

## Start the frontend independently (Windows PowerShell)

Open another PowerShell terminal at the repository root:

```powershell
Set-Location frontend
Copy-Item .env.example .env
npm install
npm run dev
```

Vite listens at `http://localhost:5173`. The frontend reads `VITE_API_BASE_URL` and `VITE_WS_BASE_URL` from its environment. Vite variables are public client configuration, never secrets.

The Mission Control pages load spacecraft, mission, telemetry, anomaly, prediction, recovery, incident/audit and model evaluation data from the backend. Model metrics are part of the model registry response; run events are retrieved through the run-scoped WebSocket replay; the API currently has no run-list or standalone event-history endpoint. The selected run is retained by the frontend so it can be reopened. Inference is requested explicitly, and unavailable models are shown as unavailable rather than replaced with demo predictions.

For local role-protected operations, use **API access** in the top bar to enter researcher, approver, or administrator tokens. These credentials are kept in browser memory only and are cleared on reload. Do not put credentials in `VITE_*` variables: they are compiled into public frontend assets. The development backend accepts unauthenticated local requests as the researcher role; approval still requires an appropriately configured approver/admin token when role tokens are enabled.

## Run checks

Backend:

```powershell
.\backend\.venv\Scripts\Activate.ps1
python -m pytest backend\tests
python -m compileall -q backend\app ml
python -m pip check
```

Frontend:

```powershell
Set-Location frontend
npm run typecheck
npm run build
```

## Optional: Docker Compose

Create `.env` from `.env.example`, then run:

```powershell
docker compose up --build
```

The compose setup is for local development, not a production deployment.

## Design references

The API and safety behavior are governed by [docs/API_CONTRACT.md](docs/API_CONTRACT.md), [docs/PROJECT_SPECIFICATION.md](docs/PROJECT_SPECIFICATION.md), and [docs/FDIR_DESIGN.md](docs/FDIR_DESIGN.md). The repository includes all approved project design documents in `docs/`.

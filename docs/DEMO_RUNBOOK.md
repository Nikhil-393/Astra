# ASTRA-X Demo Runbook

## Prerequisites

- Python 3.11+ and `backend/.venv`
- Node.js 20.19+
- API running on port 8000
- Frontend running on port 5173
- Local role tokens configured through the **API access** session dialog

## Start

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

cd frontend
npm run dev
```

Open `http://localhost:5173/dashboard` and configure a local session bearer token through **API access**. Do not place production credentials in Vite environment variables.

## Reproduce the seeded campaign

```powershell
$env:ADMIN_API_TOKEN="<local admin token>"
.\backend\.venv\Scripts\python.exe .\scripts\generate_seeded_campaign.py --seed-start 26130100 --count 63 --output .\data\processed\seeded_campaign_26130100_63.json
```

## Reproduce training

```powershell
$env:PYTHONPATH=".\;backend"
.\backend\.venv\Scripts\python.exe .\ml\train.py --future-horizon-steps 5 --random-state 42
```

Training registers models but does not activate them.

## Mission sequence

1. Select or create a spacecraft.
2. Select a synthetic profile.
3. Create a fault or normal scenario.
4. Create and start a run.
5. Wait for the injection step.
6. Run anomaly detection, prediction if a compatible active model exists, and diagnosis.
7. Create a recovery plan.
8. Observe deterministic safety checks.
9. Approve an approved action with the approver role.
10. Execute only the allowlisted virtual simulator action.
11. Observe objective-based verification.
12. Inspect telemetry, incident, audit and run-event views.

No demo action has a real-spacecraft command path.

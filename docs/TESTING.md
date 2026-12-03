# ASTRA-X Testing Status

## Executed

| Check | Result |
|---|---|
| Backend/ML pytest suite | 46 passed, 1 existing deprecation warning |
| Migration/restart focused suite | 16 passed |
| Objective FDIR focused suite | 12 passed, 12 deselected in prior targeted run |
| Frontend TypeScript and Vite build | Passed |
| npm audit | 0 critical, 0 high, 0 moderate, 0 low |
| Python pip check | No broken requirements |
| Seeded campaign | 63/63 completed |
| ML training | 103 completed runs, 56,800 windows, 16 registered models |
| SQLite restart copy | Ready HTTP 200 and interrupted run finalization verified |
| Live communication recovery | FAILED, not VERIFIED |
| Frontend route shell | Dashboard/telemetry/spacecraft/incidents loaded; authenticated dashboard populated; WebSocket reconnecting state observed |

## Executed defects and limitations

- Backend suite collection required `PYTHONPATH=.\;backend` from repository root.
- Live thermal/power recovery trials were blocked by diagnosis confidence or run execution constraints; no successful live objective recovery was observed.
- Browser final session had old recorded 403 WebSocket attempts before secure subprotocol restart; post-restart API requires another clean browser WebSocket pass.

## Not tested

- Docker build/runtime
- PostgreSQL migration/runtime
- Browser 320/375/768/1024/1440 viewport matrix
- Responsive interaction matrix
- PyTorch/LSTM training
- npm Playwright route automation matrix

## Commands

```powershell
$env:PYTHONPATH=".\;backend"
.\backend\.venv\Scripts\python.exe -m pytest -q backend\tests

cd frontend
npm run typecheck
npm run build
npm audit --json

.\backend\.venv\Scripts\python.exe -m pip check
```

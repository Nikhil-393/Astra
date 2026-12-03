# Developer scripts

Place repeatable development utilities here. Scripts must not contain credentials or connect to real spacecraft hardware.

## Reproducible end-to-end mission demo

`run_e2e_demo.py` creates a seeded synthetic communication packet-loss scenario through the API, starts a virtual run, obtains a five-step risk estimate before fault injection, runs the active anomaly and diagnosis models, and requests an FDIR plan. The script checks that the active profile and recovery catalog are simulation-only and that the required communication models are active. It never writes telemetry or evaluation rows directly to the database.

To rerun the real training pipeline against completed, run-grouped synthetic data before the live demo, use the repository root as the working directory:

```powershell
$env:PYTHONPATH = ".;backend"
.\backend\.venv\Scripts\python.exe .\ml\train.py --future-horizon-steps 5 --random-state 42
```

Training registers evaluated model versions but does not activate them. Review the persisted held-out metrics and explicitly activate suitable versions through the documented API before running the demo.

The final recovery approval and execution are opt-in. The API server and the script process must each receive the same, distinct `ADMIN_API_TOKEN` and `APPROVER_API_TOKEN` values. Configure the API's environment before starting it; then set those same values in the PowerShell window that launches the script. From the repository root:

```powershell
$env:ADMIN_API_TOKEN = "<admin token configured on the API>"
$env:APPROVER_API_TOKEN = "<distinct approver token configured on the API>"
.\backend\.venv\Scripts\python.exe .\scripts\run_e2e_demo.py --seed 26119905 --approve-and-execute
```

The run is stopped after the verification outcome is recorded. A `FAILED` verification is reported as an experimental result, not converted into a success. Use `--help` to see API URL, seed, injection-step, and timeout options. All telemetry and recovery effects remain synthetic and simulator-only.

## Seeded research campaign

`generate_seeded_campaign.py` creates balanced, independently seeded normal and fault scenarios, then creates, starts, and waits for each run through the live API and simulator. The default 36-run campaign cycles through one nominal case and two cases per subsystem in each nine-run block. Fault perturbations are synthetic experiment inputs, not spacecraft thresholds. The script refuses seed collisions and overwriting a manifest, records run/scenario IDs and ground-truth labels as it proceeds, and never writes telemetry or evaluation rows directly to the database.

Start the backend with the same database/model-artifact configuration used for training. Then, from the repository root:

```powershell
$env:ADMIN_API_TOKEN = "<admin token configured on the API>"
.\backend\.venv\Scripts\python.exe .\scripts\generate_seeded_campaign.py --seed-start 26120000 --count 36
```

The script writes a resumable progress manifest under `data\processed\`. After confirming all campaign runs are `COMPLETED`, train on the complete run groups:

```powershell
$env:PYTHONPATH = ".;backend"
.\backend\.venv\Scripts\python.exe .\ml\train.py --future-horizon-steps 5 --random-state 42
```

Training persists a run-grouped chronological split, held-out metrics, experiment records and registered (not active) models. Review class support and baseline comparisons before any manual model activation. Do not treat synthetic test scores as flight-performance evidence.

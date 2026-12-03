# NASA SMAP/MSL Dataset Integration

## Status

A real NASA SMAP/MSL Telemanom benchmark dataset was downloaded and loaded locally on 2026-11-29. The benchmark contains 81 labeled anonymized channels in the ASTRA-X environment. The external data is benchmark-only; it is not used for FDIR or recovery actions.

## Source

- Repository: <https://github.com/khundman/telemanom>
- Kaggle mirror: `patrickfleith/nasa-anomaly-detection-dataset-smap-msl`
- Missions: SMAP and MSL/Curiosity
- Dataset type: real benchmark telemetry with anonymized channels and pre-split arrays

The raw arrays are not committed or redistributed by ASTRA-X.

## Directory

```text
backend/data/nasa/
├── README.md
├── labeled_anomalies.csv
├── smap/
│   ├── train/
│   └── test/
└── msl/
    ├── train/
    └── test/
```

The downloaded Kaggle layout was flattened under `backend/data/nasa/data/data/train` and `data/data/test`. The loader accepts both documented grouped layouts and this local flat layout.

## Download

```powershell
curl.exe -L -o temp_nasa.zip "https://www.kaggle.com/api/v1/datasets/download/patrickfleith/nasa-anomaly-detection-dataset-smap-msl"
Expand-Archive -Force temp_nasa.zip backend\data\nasa
```

A Kaggle account or CLI credential may be required in deployments. If unavailable, mark NASA mode unavailable and retain synthetic mode.

## Adapter

The adapter preserves:

- Original anonymized `channel_id`
- NASA dataset name
- Pre-scaled numeric value
- Sequence index
- Dataset-provided anomaly label
- Original train/test split

It does not invent units, timestamps, subsystem mappings or physical meanings. Source timestamps are unavailable and are explicitly represented by sequence index.

## Anomaly experiment

The local benchmark command was:

```powershell
$env:PYTHONPATH=".\;backend"
.\backend\.venv\Scripts\python.exe .\ml\evaluate_nasa.py --root .\backend\data\nasa --output .\data\processed\nasa_smap_msl_evaluation.json --random-state 42
```

Actual first run:

- 81 channels
- Algorithm: Isolation Forest
- Threshold: 95th percentile of training-set anomaly scores
- Macro precision: `0.11152277464279683`
- Macro recall: `0.19985777820202988`
- Macro F1: `0.07632027211627809`

The evaluated result is at `data/processed/nasa_smap_msl_evaluation.json`.

## Safety isolation

NASA telemetry is benchmark-only:

```text
NASA telemetry → loader → adapter → anomaly benchmark
```

It cannot trigger synthetic fault injection, diagnosis, recovery policy, approval or objective recovery verification.

## Limitations

- Channel IDs are anonymized.
- The NASA data's first-letter channel categories are not sufficient for mapping to all ASTRA-X subsystems.
- Values are pre-scaled by the source; units are unavailable.
- No source timestamps exist in the `.npy` arrays.
- Benchmark metrics do not imply real spacecraft performance or flight validation.

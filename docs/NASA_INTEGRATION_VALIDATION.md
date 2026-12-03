# NASA Integration Validation

## Dataset

- Source: Telemanom public Kaggle mirror
- Status: both SMAP and MSL loaded
- Labeled channels: 81
- SMAP channels: 54
- MSL channels: 27
- Raw data location: `backend/data/nasa/data/data`
- Metadata: `backend/data/nasa/labeled_anomalies.csv`

## Live API

Verified routes:

- `GET /api/v1/nasa/status`
- `GET /api/v1/nasa/channels`
- `GET /api/v1/nasa/channels/{channel_id}`
- `POST /api/v1/nasa/evaluate`

Live status:

- 81 labeled channels
- 54 SMAP channels
- 27 MSL channels
- no subsystem mapping
- no FDIR/recovery connection

## Benchmark

CLI experiment on all 81 channels:

- Algorithm: Isolation Forest
- Threshold: 95th percentile of training anomaly scores
- Macro precision: `0.11152277464279683`
- Macro recall: `0.19985777820202988`
- Macro F1: `0.07632027211627809`

Output:

- `data/processed/nasa_smap_msl_evaluation.json`

A live SMAP API experiment was also executed:

- 54 channels
- Precision: `0.08451024214884086`
- Recall: `0.21815656206077347`
- F1: `0.054397212325727085`
- False alarm rate: `0.1871591964835558`

## Tests

- Backend suite: 46 passed
- Synthetic simulator/FDIR regression: 12 passed
- Frontend production build: passed
- NASA loader tests: 3 passed in the NASA/intelligence subset
- npm audit: 0 vulnerabilities
- Python pip check: no broken requirements

## Browser

Telemetry page source selector can select NASA SMAP/MSL and display a real channel chart. Evaluation page exposes benchmark status and run controls.

## Isolation

NASA benchmark telemetry does not create recovery plans or alter FDIR state. Synthetic fault injection remains the only controlled FDIR demonstration path.

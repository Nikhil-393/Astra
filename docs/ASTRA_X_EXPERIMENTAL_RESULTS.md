# ASTRA-X Experimental Results

**Experiment:** `44212248-30a9-4193-a81f-28c4c8a5e972`
**Dataset:** `693ff231-4f0a-4ecf-be29-b14967bf79e4`
**Source:** completed ASTRA-X synthetic runs
**Status:** TRAINED; no models were activated

## Dataset and split

- Completed runs: 103
- Scenarios: 102
- Window samples: 56,800
- Split: 61 train / 21 validation / 21 test complete run groups
- Split method: chronological complete-run grouping
- Feature pipeline: `astra-x-window-features-v1`
- Horizon: 5 simulation steps
- Random seed: 42

The test-set run IDs do not overlap with train or validation IDs.

## Key held-out results

| Subsystem | Task | Algorithm | Precision | Recall | F1 | False-alarm rate |
|---|---|---|---:|---:|---:|---:|
| Communication | Anomaly | Statistical | 1.000 | 0.616 | 0.762 | 0.000 |
| Communication | Anomaly | Isolation Forest | 0.775 | 0.992 | 0.870 | 0.050 |
| Communication | Diagnosis | Random Forest | — | — | 1.000 macro | — |
| Communication | Risk | Random Forest | 0.000 | 0.000 | 0.000 | 0.011 |
| Power | Anomaly | Statistical | 1.000 | 0.520 | 0.684 | 0.000 |
| Power | Anomaly | Isolation Forest | 1.000 | 1.000 | 1.000 | 0.000 |
| Power | Diagnosis | Random Forest | — | — | 0.740 macro | — |
| Power | Risk | Random Forest | 0.000 | 0.000 | 0.000 | 0.001 |
| Propulsion | Anomaly | Statistical | 0.714 | 0.065 | 0.119 | 0.003 |
| Propulsion | Anomaly | Isolation Forest | 0.865 | 1.000 | 0.928 | 0.016 |
| Propulsion | Diagnosis | Random Forest | — | — | 0.750 macro | — |
| Propulsion | Risk | Random Forest | 0.000 | 0.000 | 0.000 | 0.000 |
| Thermal | Anomaly | Statistical | 1.000 | 0.408 | 0.580 | 0.000 |
| Thermal | Anomaly | Isolation Forest | 1.000 | 0.496 | 0.663 | 0.000 |
| Thermal | Diagnosis | Random Forest | — | — | 0.661 macro | — |
| Thermal | Risk | Random Forest | 0.000 | 0.000 | 0.000 | 0.000 |

## Risk-model limitations

Held-out risk F1 was 0.000 for all four subsystem models. Communication Brier score was 0.0482, power 0.0308, propulsion 0.0353, and thermal 0.0358. These scores demonstrate weak future-fault ranking and no fault-positive recall, not a validated predictive capability.

## Confusion matrices

Representative high-level confusion matrices are persisted in the experiment JSON:

- Communication diagnosis: `[[50,0,0],[0,75,0],[0,0,715]]`
- Power diagnosis: `[[740,0,0,0],[0,0,0,0],[0,0,50,0],[0,4,0,46]]`
- Propulsion diagnosis: `[[763,0,0,0],[0,0,0,0],[0,0,2,0],[0,0,0,75]]`
- Thermal diagnosis: `[[715,0,0,0],[0,45,0,5],[33,0,42,0],[0,0,0,0]]`

The actual JSON remains authoritative: `data/processed/experiment_44212248-30a9-4193-a81f-28c4c8a5e972.json`.

## Failure cases

- Weak or absent risk recall.
- Rare classes have low test support.
- Thermal and power diagnosis macro-F1 remains below useful research thresholds.
- Isolation Forest false alarms remain present in communication and propulsion.
- Statistical anomaly models miss a substantial fraction of faults.

## Provenance and reproducibility

- Experiment manifest and dataset checksum are persisted.
- Training uses only completed synthetic runs.
- Training does not activate models.
- The optional LSTM was not executed because PyTorch is unavailable.
- Synthetic scores do not represent real spacecraft performance.

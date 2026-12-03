# ASTRA-X Research Dataset

**Status:** ACTUAL, synthetic data generated through the ASTRA-X API and simulator

ASTRA-X telemetry is synthetic research data. It is not NASA telemetry and is not a representation of validated spacecraft operating thresholds.

## Dedicated seeded campaign

A dedicated campaign generated 63 independent completed runs through `scripts/generate_seeded_campaign.py`.

- Seed range: `26130100` through `26130162`
- Completed: 63
- Partial/failed: 0
- Scenario step policy: 40 steps, one-second nominal interval
- Inference: future training horizon 5 steps
- Generator: `astra-x-synthetic-telemetry-v1`
- Mission: `ASTRA-X Virtual Vehicle`
- Manifest: `data/processed/seeded_campaign_26130100_63.json`

## Scenario distribution

Each nine-run cycle contains:

| Case | Runs per 9-run cycle |
|---|---:|
| NORMAL | 1 |
| POWER sudden abnormality / stuck sensor | 2 |
| THERMAL drift / sudden abnormality | 2 |
| COMMUNICATION packet loss / missing telemetry | 2 |
| PROPULSION spike / sudden abnormality | 2 |

## Seed strategy

Each scenario receives a unique integer seed. Seeds preserve normal signals, controlled noise, fault timing and ground-truth labels. Seed-preservation is represented by scenario and run records.

## Fault intensity and onset

- Injection step: 15 in the campaign manifest
- Power: bus-voltage sudden change and stuck sensor
- Thermal: radiator-temperature drift and sudden change
- Communication: packet loss and missing telemetry
- Propulsion: thrust spike and sudden change
- Combined faults already exist in older scenarios and are included in the complete dataset loader only as completed-run samples

## Training dataset

The final training invocation used all 103 completed synthetic runs visible to the loader.

- Dataset: `synthetic_windows_693ff231-4f0a-4ecf-be29-b14967bf79e4.jsonl`
- Window count: 56,800
- Scenario count: 102
- Subsystems: POWER, THERMAL, COMMUNICATION, PROPULSION
- Training run groups: 61
- Validation run groups: 21
- Test run groups: 21
- Split strategy: chronological complete-run groups
- Future horizon: 5 steps
- Random seed: 42

## Ground truth

Scenario fault metadata supplies simulated labels. A fault is active from its injection step; sensor-spike labels are active for the injection step only. Diagnosis is currently single-label and simultaneous faults use the first active injection label.

## Limitations

- Synthetic class distributions are highly uneven.
- 43,786 of 56,800 windows are nominal.
- Communication packet loss dominates some anomaly samples.
- Several rare fault classes have insufficient test support.
- Telemetry is generated, not measured.
- Existing completed runs were combined with the dedicated campaign; complete-run isolation was still preserved in the chronological split.

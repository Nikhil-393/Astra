# ASTRA-X Machine-Learning Design

**Initial framework:** Scikit-learn  
**Future framework:** PyTorch behind the same inference interface  
**System role:** Advisory detection, diagnosis, and risk estimation; never action authority

## 1. Design objectives and boundaries

The ML pipeline supports research comparisons on clearly labeled synthetic telemetry and, optionally, separately governed imported datasets. It provides anomaly scores, fault-class hypotheses, or future-risk estimates with provenance and uncertainty. Deterministic FDIR safety policy—not an ML model—decides whether a simulation-only action is eligible.

No model is presumed to generalize to flight telemetry. ASTRA-X does not define real spacecraft limits or treat a trained score as proof of failure.

## 2. Initial tasks

| Task | Initial approach | Output |
|---|---|---|
| Statistical anomaly baseline | Per-feature training statistics, median imputation, and a 3-sigma model-score threshold | Maximum absolute training z-score; algorithmic score threshold, not an operating limit |
| Unsupervised anomaly detection | Scikit-learn Isolation Forest; threshold set from the training-score 95th percentile | Negative isolation-forest score, explicitly labelled and evaluated against synthetic labels |
| Fault classification | Random Forest trained only when a subsystem has at least two labels (including `NOMINAL`); compared with a majority-class baseline | Ranked synthetic fault-class hypotheses and feature-importance explanations |
| Risk estimation | Random Forest estimates a new subsystem fault within a configured future step horizon | Uncalibrated model score, target and horizon; Brier score and prediction lead time are reported |
| Sequence comparison | Optional PyTorch LSTM autoencoder and LSTM risk classifier | Requires optional PyTorch installation and contiguous history; comparison only |

Algorithm choice is an experiment, not a requirement to use a named model. Compare each advanced algorithm against the simple baseline used for its task and record the reason for selecting a model.

## 3. Data generation and labeling

The simulator should provide nominal synthetic behavior and configurable fault-injection scenarios. Synthetic generation parameters must be marked as simulation assumptions, not physical spacecraft truth. Each injected event should have a ground-truth label stored separately from model inputs to prevent target leakage.

Fault labels should be defined in a controlled taxonomy and versioned. Initial examples may include generic simulation classes such as `POWER_OUTPUT_DEVIATION`, `THERMAL_RESPONSE_DEVIATION`, `COMMUNICATION_LINK_DEGRADATION`, and `PROPULSION_RESPONSE_DEVIATION`; these are synthetic labels, not validated spacecraft failure modes. Include `NOMINAL`, `UNKNOWN`, and data-quality labels where appropriate.

Prefer scenario- and run-level provenance: split train/validation/test by scenario or run rather than randomly splitting adjacent time windows. Keep fault-injection metadata out of features unless explicitly part of an experiment.

## 4. Training data structure

The initial trainer writes versioned JSON Lines for reproducibility. A window-level record follows this shape (feature values and IDs below are schema examples, not spacecraft operating values):

```json
{
  "schema_version": "1.0",
  "sample_id": "uuid",
  "dataset_id": "uuid",
  "spacecraft_id": "uuid",
  "scenario_id": "uuid",
  "run_id": "uuid",
  "subsystem": "POWER",
  "source_type": "SIMULATED",
  "metric_schema_revision": "profile-revision-id",
  "window_start": "RFC3339 UTC",
  "window_end": "RFC3339 UTC",
  "reading_ids": ["uuid"],
  "features": {
    "metric_a__value": 0.0,
    "metric_a__delta": null,
    "metric_a__rolling_mean": 0.0,
    "missing_fraction": 0.0,
    "suspect_fraction": 0.0
  },
  "labels": {
    "anomaly": 0,
    "fault_class": "NOMINAL",
    "future_fault": 0,
    "confidence": "GROUND_TRUTH_SYNTHETIC"
  },
  "injection": null,
  "generator_revision": "string",
  "created_at": "RFC3339 UTC"
}
```

Numeric feature examples are schema placeholders only; they are not recommended or real operating values. Feature names are profile-metric-derived; metric units and schema are carried by the profile revision. `future_fault` is `null` for right-censored windows too close to the run end to observe the full configured horizon. Ground-truth injection records are stored in the separate `injection` field and never enter `features`. The JSONL records include `reading_ids` for traceability.

The initial classifier is single-label. For simultaneous active injections in one subsystem, training assigns the first configured active fault's ground-truth label; it does not yet produce multi-label hypotheses. This limitation must be considered when interpreting simultaneous-fault test results.

The trainer writes a neighboring JSON manifest containing dataset ID/schema/source/provenance, generator and profile revisions, feature schemas, label taxonomy revision, pipeline version, future horizon, time range, scenario/run/sample counts, class counts, complete-run chronological train/validation/test assignment, data-file name, and SHA-256 checksum. Imported benchmark data must preserve its source provenance and cannot initiate recovery.

The initial explainability output uses Random Forest global feature importance combined with distance from a training median as a readable heuristic, not a causal explanation or SHAP attribution. LSTM anomaly explanations rank per-feature reconstruction residuals.

## 5. Feature pipeline

1. Validate source and metric schema; reject or quarantine incompatible units and invalid values.
2. Order by event time, handle duplicates per documented policy, and create explicit fixed/event-based windows.
3. Compute only documented features: profile-normalized values where configured, rolling statistics, deltas/rates, missingness, quality counts, and subsystem-specific synthetic features.
4. Fit preprocessing only on the training partition. Persist imputer/scaler/encoder and feature ordering with the model.
5. Avoid target leakage from scenario IDs, fault-injection flags, post-event values, or future windows.
6. Keep unit and feature-schema compatibility checks at inference time. Missing/unknown required features produce `INSUFFICIENT_DATA` or `UNAVAILABLE`, not fabricated zeros unless the pipeline explicitly documents and validates that representation.

## 6. Training, evaluation, and release

### Split policy

Order runs by first telemetry timestamp and assign complete runs to chronological train/validation/test partitions (nominal fractions 60/20/20). Require at least three completed runs. No windows from a run cross partitions. Persist the split manifest and dataset checksum with each registered model/evaluation.

### Metrics

- Classification: per-class precision/recall/F1, macro-F1, confusion matrix, and Brier score where scores are used; a Brier score does not itself calibrate a model.
- Anomaly detection: precision/recall/F1, confusion matrix, false-positive rate, false alarms per simulated hour, and detection latency.
- Risk estimation: precision/recall/F1, confusion matrix, Brier score, and lead time for predictions inside the labelled horizon.
- Diagnosis: per-class precision/recall/F1, macro-F1, confusion matrix, and majority-class baseline.
- Compare advanced anomaly detection with the statistical baseline, diagnosis with a majority-class baseline, and optional sequence models with the corresponding simpler model. Report class imbalance, data volume, confidence intervals where feasible, and known limitations.

Metrics on synthetic data measure performance on that synthetic generator distribution only.

### Model lifecycle

Offline training saves a result JSON, dataset JSONL/manifest, model artifacts, registry records, and evaluation records. Models enter `REGISTERED`; the administrator-only activation route requires a persisted evaluation, chronological run split, simulated-data provenance, and a verified local artifact checksum. The current registry route activates eligible registered records directly; a separate review/rollback workflow is future work. Activation is an operational registry decision, not a flight-validation claim. Store model artifact checksum, dataset manifest, label taxonomy, feature pipeline version, code/environment versions, parameters, split manifest, metrics, and reviewer/time metadata. Artifact loading is restricted to registered relative paths under the configured model directory and verifies SHA-256 before deserialization.

Inference records retain the exact model and feature-pipeline versions. A model failure is explicit; monitoring rules continue independently.

## 7. Inference contract

All model adapters return a typed result:

```text
InferenceResult:
  status: AVAILABLE | INSUFFICIENT_DATA | UNAVAILABLE | FAILED
  task: ANOMALY_DETECTION | FAULT_CLASSIFICATION | RISK_ESTIMATION
  model_version_id
  feature_pipeline_version
  input_window: {start, end, reading_ids or stable digest}
  outputs: task-specific typed scores/hypotheses
  score_semantics
  generated_at
  warnings[]
```

Scores from different model versions are not comparable without declared semantics/calibration. A threshold on an anomaly score is itself a versioned simulation/model policy, not an implicit real-world limit. The result cannot carry executable actions.

The REST implementation is under `/api/v1`:

- `GET /intelligence/status` reports model registry and artifact/runtime availability.
- `POST /intelligence/runs/{run_id}/anomaly-detection` accepts a subsystem and optional model ID.
- `POST /intelligence/runs/{run_id}/failure-prediction` accepts a subsystem, exact trained horizon in steps, and optional model ID.
- `POST /intelligence/anomalies/{anomaly_id}/diagnosis` accepts an optional model ID.

All three inference operations require an `ACTIVE` compatible model. No active model returns `UNAVAILABLE` with empty outputs; missing history returns `INSUFFICIENT_DATA`. Feature schema incompatibility and artifact/checksum failures are explicit errors. Random Forest class probabilities and risk scores are not calibrated and cannot trigger FDIR or recovery.

Persisted anomaly, diagnosis, and prediction results are also appended to the run-scoped WebSocket event history using the API contract's corresponding event types. These notifications do not grant command or recovery authority.

## 8. Drift, monitoring, and retraining

Track feature distributions, quality/missingness, score distributions, and label performance when labels are available. For synthetic runs, distinguish generator-version shift from model drift. Alert on monitoring degradation; do not automatically retrain and deploy without validation. Retain model-specific decision thresholds and calibration artifacts.

## 9. Implemented workflows

Train from the repository root with the backend virtual environment active:

```powershell
python ml\train.py --future-horizon-steps 5 --random-state 42
```

Artifacts are saved to `models/`; the JSONL dataset, dataset manifest, and experiment result default to `data/processed/`. Change paths with `--artifact-dir` and `--results-dir`. Only completed synthetic runs with a `SIMULATED_ONLY` profile are eligible. The default experiment compares statistical and Isolation Forest anomaly detectors, trains per-subsystem Random Forest diagnosis/risk models when both class labels are present, and saves evaluation metrics and split metadata.

PyTorch is optional. Install it with `python -m pip install -r ml\requirements-advanced.txt`, then use `--include-lstm`. LSTM experiments are skipped when the dependency or sufficient contiguous sequence data is unavailable; inference also reports runtime availability.

For generic NASA benchmark evaluation, first obtain the dataset separately and place local arrays in either nested `SMAP/` and `MSL/` folders or a flat `train/`, `test/`, optional `test_label/` layout with `labeled_anomalies.csv`. Run:

```powershell
python ml\evaluate_nasa.py --root data\raw\nasa_smap_msl
```

This fits Isolation Forest on each channel's training array, thresholds using only training scores, and evaluates against test labels. It does not download data, persist an ASTRA-X model, or map anonymized channels to spacecraft subsystems.

## 10. PyTorch extension

PyTorch may be introduced for sequence or representation experiments after the baseline and dataset pipeline are stable. It must implement the same adapter contract, carry deterministic/reproducibility metadata, pass identical schema/safety checks, and be evaluated with the same leakage-resistant split policy. It does not change the FDIR safety authority.

## 11. Required tests

- Feature order and units stable across train/inference.
- Time-aware grouped split has no run/window overlap.
- Synthetic injection labels are excluded from inference features unless explicitly approved for an experiment.
- Incompatible schema/model artifacts fail explicitly.
- Model timeout/error produces explicit status and cannot trigger recovery.
- Output scores preserve semantics and provenance.
- All ML-generated plans, if any future planner proposes them, still pass the deterministic action allowlist and safety gate; initial scope uses no ML-generated action selection.

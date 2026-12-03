# ASTRA-X Synthetic Telemetry Simulator

## Scope and provenance

The simulator produces **synthetic research data only**. It is not based on NASA measurements, a flight telemetry archive, validated spacecraft dynamics, or a hardware interface. Values below are illustrative software-generator parameters, not engineering recommendations, safe operating ranges, or spacecraft limits. No external spacecraft operation is executed.

The simulator runs as a single-process backend worker. Starting a run starts generation; pause/resume/stop use the existing run lifecycle routes. Each simulation step persists telemetry and a run event in a database transaction. WebSocket clients receive those persisted events through the existing replay stream. A run completes after `step_policy.max_steps`.

## Generated signal catalog

The active simulation profile selects which named metrics are emitted. A run must configure at least one supported metric for each subsystem. Units must exactly match this catalog.

| Subsystem | Metric | Unit | Illustrative synthetic signal |
|---|---|---|---|
| `POWER` | `bus_voltage` | `V` | 28.0 base with a load offset and slow sine variation |
| `POWER` | `battery_charge_pct` | `%` | 82.0 base, slow synthetic depletion per step, and variation |
| `POWER` | `solar_current` | `A` | Synthetic sunlight-phase sine signal |
| `THERMAL` | `radiator_temp` | `degC` | 12.0 base plus synthetic thermal load, phase, and profile bias |
| `THERMAL` | `electronics_temp` | `degC` | 18.0 base plus synthetic thermal load and phase |
| `COMMUNICATION` | `signal_strength_dbm` | `dBm` | -82.0 base plus link-quality offset and phase |
| `COMMUNICATION` | `packet_delivery_ratio` | `ratio` | Bounded synthetic ratio near 0.96-1.0 before faults |
| `COMMUNICATION` | `latency_ms` | `ms` | Synthetic link-quality and phase-dependent latency |
| `PROPULSION` | `tank_pressure_kpa` | `kPa` | 1180.0 base with slow synthetic depletion and phase |
| `PROPULSION` | `thrust_estimate_n` | `N` | Synthetic activity-scaled estimate |
| `PROPULSION` | `propellant_flow_g_s` | `g/s` | Synthetic activity-scaled flow |

These constants make repeatable example curves only. They are not calibrated and must not be used as thresholds or as evidence about real spacecraft behavior. The API does not define default synthetic limits.

For exact reproducibility and review, the current generator equations are:

```text
t = step_index * interval_seconds
N(metric, step) = seeded Gaussian noise with standard deviation sigma(metric) * noise_scale

POWER:
  bus_voltage       = 28 - 0.45*electrical_load + 0.25*sin(t/180) + N(0.08)
  battery_charge_pct= 82 - 0.04*electrical_load*step + 1.5*sin(t/360) + N(0.25)
  solar_current     = 4.2*solar_scale + 0.8*solar_scale*max(0,sin(t/180)) + N(0.12)
THERMAL:
  radiator_temp     = 12 + 5*thermal_load + 1.8*sin(t/240) + thermal_bias_c + N(0.35)
  electronics_temp  = 18 + 7*thermal_load + 1.2*sin(t/240 + 0.4) + thermal_bias_c + N(0.30)
COMMUNICATION:
  signal_strength_dbm = -82 + 9*communication_link_quality + 2*sin(t/120) + N(0.45)
  packet_delivery_ratio = clamp(0, 1, 0.96 + 0.035*communication_link_quality
                                + 0.008*sin(t/120) + N(0.004))
  latency_ms        = 180 + 110/communication_link_quality
                      + 25*abs(sin(t/120)) + N(3.0)
PROPULSION:
  tank_pressure_kpa = 1180 - 0.08*propulsion_activity*step
                      + 3.5*sin(t/180) + N(1.0)
  thrust_estimate_n = 0.6 + 1.4*propulsion_activity
                      + 0.15*propulsion_activity*sin(t/90) + N(0.025)
  propellant_flow_g_s = 0.01 + 0.045*propulsion_activity
                        + 0.004*propulsion_activity*abs(sin(t/90)) + N(0.001)
```

`N(sigma)` denotes independent per-metric/per-step Gaussian noise generated from a stable hash of the typed scenario seed, subsystem, metric key, and step. The communication ratio is clamped only as a mathematical signal property; it is not a detection boundary.

### Operating profile

Scenarios may set the following unitless or synthetic profile controls. Defaults are provided by the software and can be overridden:

| Field | Default | Effect |
|---|---:|---|
| `noise_scale` | 1.0 | Multiplier on each signal's small, deterministic Gaussian noise |
| `electrical_load` | 1.0 | Synthetic electrical load offsets and charge trend |
| `solar_scale` | 1.0 | Scales the synthetic solar-current curve |
| `thermal_load` | 1.0 | Scales synthetic thermal offsets |
| `thermal_bias_c` | 0.0 | Synthetic temperature offset in degrees Celsius |
| `communication_link_quality` | 1.0 | Scale parameter for synthetic link signals; not a link-quality threshold |
| `propulsion_activity` | 0.25 | Scales synthetic thrust and flow signals |

The controlled-noise samples are derived from the scenario seed, subsystem, metric key, and step index. Repeating the same scenario seed and configuration reproduces the numeric values. UUIDs and wall-clock timestamps differ between runs. The scenario's `step_policy.interval_seconds` determines simulated-time spacing; `speed_multiplier` changes wall-clock pacing only.

## Fault injection and labels

Faults are immutable scenario configuration. Each entry contains `fault_id`, `subsystem`, `metric_key`, `fault_type`, `severity`, `injection_step`, `parameters`, `expected_detection`, and `ground_truth_labels`. The scenario's stored `seed` is the random seed for all its faults and signals. `injection_step` is zero-based; simulated injection time is `step_index * interval_seconds` after run start.

| Fault type | Parameters | Simulator effect | Data quality / sensor validity |
|---|---|---|---|
| `GRADUAL_DEGRADATION` | `rate_per_step` in `(0, 1]` | Each step subtracts `abs(current_value) * min(rate_per_step * elapsed_fault_steps, 0.95)` | `VALID` / true: synthetic subsystem behavior, not a sensor defect |
| `SUDDEN_VALUE_CHANGE` | finite `delta` | Adds the same synthetic offset from injection onward | `VALID` / true |
| `SENSOR_DRIFT` | finite `drift_per_step` | Adds a growing offset from injection onward | `SUSPECT` / false |
| `SENSOR_SPIKE` | finite `delta` | Adds an offset for the injection step only | `SUSPECT` / false for the spike sample |
| `STUCK_SENSOR` | optional finite `stuck_value` | Holds the target at the previous deterministic sample, or the supplied synthetic value | `SUSPECT` / false |
| `MISSING_TELEMETRY` | none | Emits a timestamped null-valued sample marker | `MISSING` / false; stored in `telemetry_gaps` |
| `COMMUNICATION_PACKET_LOSS` | `loss_fraction` in `[0, 1]` | Scales `packet_delivery_ratio` by the retained fraction | `VALID` / true: a synthetic communication-system effect |

Fault `severity` and `expected_detection` are experiment labels only; they do not activate a detector or assert that detection occurred. Ground-truth labels are saved with the scenario for later scoring and must not be displayed as model output. Multiple fault definitions can overlap in one scenario, including on the same metric. A missing sample takes precedence over other same-step faults. Fault injection cannot invoke recovery or any external operation.

Seven templates are available from `GET /api/v1/simulator/presets`: normal baseline, power gradual degradation, thermal sensor drift, communication packet loss, propulsion sensor spike, stuck power sensor, and simultaneous faults. Fault templates use injection step 5; increase scenario `max_steps` or edit the injection step when using a preset. Presets are templates, not full scenarios; the caller must supply a scenario name, active profile revision, step policy, and random seed when creating a scenario.

## Operations and API behavior

- `POST /runs/{run_id}/start`, `/pause`, `/resume`, and `/stop` control the simulation runtime as part of the existing run lifecycle.
- `PATCH /runs/{run_id}/simulation-speed` accepts `{ "speed_multiplier": number }` from greater than zero to 50. The default is 1.0. The setting is process-local and resets to 1.0 after backend restart.
- `POST /runs/{run_id}/reset` requires a terminal run and creates a new `QUEUED` run from the same immutable scenario and seed. It preserves the original run, telemetry, ground truth, and audit history.
- `GET /runs/{run_id}/telemetry-gaps` lists persisted missing-sample markers. The spacecraft telemetry collection remains numeric readings; absent values are not stored as fake zeroes.
- `GET /simulator/presets` returns typed preset metadata.

The simulator writes readings to `telemetry_readings` with `source_type=SIMULATED`, run/scenario/profile identifiers, unit, quality, and generator revision. Missing samples go to `telemetry_gaps`, which retains the timestamp and metric identity without inventing a numeric value. Each step publishes a `telemetry.batch` event through the WebSocket contract, including `mission_id` (the run UUID), `sensor_validity`, and generator revision.

## Current limitations

- The simulation is a lightweight deterministic signal generator, not a validated physical model.
- The runtime worker and speed controls are process-local. Run one backend worker; multi-process/multi-host coordination is not implemented.
- `expected_detection` is metadata only. The simulator does not create anomaly, diagnosis, or prediction results.
- Scenario limits remain profile-authored synthetic values and are not applied as hardware limits.
- Recovery remains simulation-only and is blocked unless a separate safe action catalog/executor is implemented.

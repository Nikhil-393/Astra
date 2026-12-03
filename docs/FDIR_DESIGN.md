# ASTRA-X FDIR and Safety Architecture

**Scope:** Fault detection, isolation/diagnosis, and recovery decisions inside virtual spacecraft simulation only  
**Safety boundary:** No physical hardware, spacecraft command link, radio, or external actuation interface exists in this project

## 1. Principles

1. Recovery is a simulation state transition, never a command to a real system.
2. Detection/diagnosis and safety authorization are separate responsibilities.
3. Models provide evidence and hypotheses, not authority to execute.
4. Every action is selected from a versioned server-side allowlist with a typed parameter schema.
5. Missing, stale, invalid, ambiguous, or contradictory evidence fails closed.
6. Safety is checked when proposing, approving, and immediately before execution.
7. All decisions and state transitions are auditable and reproducible.

## 2. FDIR lifecycle

```text
MONITOR
  -> DETECT
  -> DIAGNOSE
  -> PLAN
  -> SAFETY_GATE
      -> BLOCKED
      -> PENDING_APPROVAL (human mode)
      -> APPROVED (eligible autonomous-simulation policy)
  -> EXECUTE_SIMULATION
  -> VERIFY
      -> VERIFIED
      -> FAILED / ABORTED / INCOMPLETE
```

The implemented API does not introduce `FDIR_SAFE_HOLD` or `FDIR_ESCALATED` states. The simulation run keeps its normal lifecycle state. The primary records are `AnomalyEvent`, `FaultDiagnosis`, `RecoveryPlan`, `RecoveryAction`, and `AuditEvent`. A diagnosis may be `UNKNOWN` or `INSUFFICIENT_DATA`; neither can be converted into a guessed class for convenience.

## 3. Detection and diagnosis

### Detection

- Deterministic rules compare synthetic readings against user-authored, versioned profile entries with matching units.
- Data-quality monitors identify missing, stale, invalid, out-of-order, or inconsistent readings.
- Optional ML detectors attach scores and model semantics independently from rule results.
- Every event retains contributing reading IDs, detector/rule revision, profile revision, source type, and timestamps.
- The system does not ship operational limits. An absent profile entry means no limit check, not a default threshold.

### Diagnosis/isolation

Correlate subsystem, time window, configured rule evidence, data quality, and optional ML hypotheses. Preserve competing hypotheses and uncertainty. Diagnosis policy can require minimum evidence or confidence, but those values are profile-defined simulation policy and are not represented as universal spacecraft limits. Contradictions or low confidence produce hold/unknown, not automatic recovery.

## 4. Simulation action catalog

The server exposes catalog revision `astra-x-simulation-recovery-v1` through `GET /api/v1/recovery-policies`. The catalog is finite and server-owned. A profile must explicitly list the action IDs it permits; unknown IDs are rejected at profile validation. Effects are typed synthetic operating-profile changes applied only to the current run's in-process simulator state. They do not mutate a shared scenario or invoke a device, process, network endpoint, or spacecraft command transport.

| Subsystem | Action IDs | Synthetic effect |
|---|---|---|
| POWER | `POWER_SAVE_MODE`, `POWER_SHED_NONCRITICAL_LOAD` | Bounded reduction to the run's synthetic electrical load |
| THERMAL | `THERMAL_SIMULATED_LOAD_REDUCTION`, `THERMAL_BACKUP_COOLING` | Bounded reduction to synthetic thermal load; backup-cooling option also applies a synthetic temperature bias |
| COMMUNICATION | `COMMUNICATION_RETRY`, `COMM_REDUNDANT_LINK_SWITCH` | Bounded improvement or selection of the run's synthetic link-quality value |
| PROPULSION | `PROPULSION_SIMULATED_SAFE_MODE`, `PROPULSION_SIMULATED_ISOLATION` | Bounded reduction or suppression of synthetic propulsion activity |

These are research simulation actions, not flight procedures. All values and effects are synthetic modeling assumptions, not operational thresholds or recommendations. The catalog records risk, approval requirements, autonomous eligibility, rollback support, a versioned objective-verification policy, finite timeout, cooldown, and a per-run repetition cap. The verification policy names subsystem metrics and desired directions, minimum samples, consecutive stable samples, baseline sample count, timeout, preconditions, and failure conditions. Metric names are checked against the simulator's generated metrics/profile; for example, propulsion verification uses `tank_pressure_kpa`, `thrust_estimate_n`, and `propellant_flow_g_s`. No API accepts arbitrary executable commands, scripts, URLs, or external device addresses.

## 5. Safety gate

The gate evaluates a versioned set of checks and records each result as `PASS`, `BLOCK`, or `NOT_APPLICABLE`, with rule reference and evidence.

### Implemented checks

At proposal and again before approval/execution, the deterministic evaluator records `PASS`, `BLOCK`, or `NOT_APPLICABLE` checks for: running run state; active simulated-only immutable profile; operating mode; simulated anomaly source and run/spacecraft association; persisted candidate diagnosis and matching anomaly; top-hypothesis confidence and separation from the second candidate; supported subsystem/fault-class mapping; action allowlisting; valid run-scoped linked telemetry and simulation-step freshness; no other active plan; no duplicate trigger; per-run action repeat budget; cooldown; in-process simulator identity; and finite action timeout. Any blocked or unevaluable required check fails closed.

Confidence, ambiguity margin, freshness window, cooldown, timeout, verification window, and approval expiry are software policy settings in the profile. They are not spacecraft operating thresholds. This implementation verifies the run profile is active and simulated-only and binds to the catalog revision; it does not claim additional model-based or physical interlock coverage.

## 6. Approval and operating modes

The API derives the mode from profile flags:

- `MONITOR_ONLY`: autonomy and mandatory approval are both disabled; a plan cannot authorize an action.
- `HUMAN_APPROVED`: approval is required and autonomy is disabled; the plan waits in `PENDING_APPROVAL`.
- `AUTONOMOUS_SIMULATED`: autonomy is enabled and approval is not required; only catalog actions marked low-risk/autonomous-eligible can pass without an approver. High-risk or catalog approval-required actions still require human approval.

Enabling both flags is invalid. The profile defaults remain approval-required and autonomy-disabled. Autonomous mode does not start execution by itself: after the plan is marked `APPROVED`, an authorized researcher/admin must call the execute endpoint to queue it. Approval cannot be by the plan creator. Approval is time-limited and binds to the catalog revision, action ID, evidence IDs, and current safety assessment. Approval and execution re-run the safety gate. Rejection, cancellation, expiry, and safety-gate blocks are recorded.

## 7. Execution, verification, and failure

Execution is queued only after the POST execute endpoint passes the same gate again. On a subsequent simulator step, the simulator applies the typed effect to a `SimulationRecoveryState` profile overlay for that run, records the before/applied overlay, action count, step, timeout, and objective-verification snapshot, then generates and observes synthetic telemetry. Shared scenario values remain unchanged.

### Objective-based verification (`objective-baseline-v1`)

`VERIFIED` is allowed only when **every configured objective** meets its expected direction for the complete required consecutive sample window:

- `AT_LEAST_BASELINE_MINIMUM`: every sample must be at least the reference lower bound.
- `AT_MOST_BASELINE_MAXIMUM`: every sample must be at most the reference upper bound.
- `WITHIN_BASELINE_ENVELOPE`: every sample must lie within both reference bounds.

Reference bounds come first from matching, enabled, unit-compatible, versioned profile-authored synthetic limits. For any required bound not configured there, the verifier uses a valid pre-injection baseline from the same run and subsystem, excluding the fault-onset step and later readings. The baseline must include at least the policy's configured number of valid, simulated samples; its observed envelope is recorded with reading IDs and profile provenance. This is a relative synthetic comparison, not a spacecraft limit. No flight/real operating threshold is supplied or inferred.

The policy evaluates only metrics selected by the immutable profile. At least one objective must be configured. A configured objective with no valid baseline or synthetic limit, absent/non-finite/invalid post-action telemetry, insufficient consecutive samples, or expired verification window yields `INCOMPLETE`. Valid telemetry outside any objective yields `FAILED`, even if its variability is low or decreasing. A temporary improvement followed by an out-of-objective sample cannot pass the consecutive-window check. Missing verification policy is always `INCOMPLETE`, never `VERIFIED`.

Only an action whose catalog entry explicitly marks rollback as supported can restore the prior run-local overlay after `FAILED` or `INCOMPLETE`; the verification result records whether that pre-authorized rollback occurred. Non-reversible actions preserve their effect and record the unresolved failure. Run termination while an action is active yields `ABORTED`; the simulator does not claim verification after termination.

Historical recovery records produced by the former variance-only verifier are not rewritten. Their status and audit history remain intact, but a missing `method`/`policy_version` means they are **legacy variance-only results and do not establish subsystem health recovery**. The UI displays this caveat alongside the original recorded outcome.

Plan outcomes are `BLOCKED`, `PENDING_APPROVAL`, `APPROVED`, `EXECUTING`, `VERIFIED`, `FAILED`, `ABORTED`, `INCOMPLETE`, `REJECTED`, and `CANCELLED`. Action outcomes are `PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `ABORTED`, and `INCOMPLETE`. Dispatch alone never marks success. Repeated recovery requires a new plan and must pass duplicate, cooldown, and bounded-repeat gates.

## 8. Recovery plan and audit records

Each plan captures:

- Trigger anomaly and diagnosis IDs, source type, reading evidence, and time window.
- Profile revision, action catalog revision, synthetic operating mode, recommendations, and policy checks.
- Candidate rationale, expected effects, expiry, and required approvals.
- Every gate result and its evaluation time.
- Actor/service identity, approval/rejection/cancellation reasons.
- Action start/completion, simulated state change, verification, and failure code. Retry count is not currently a separate field.

Audit events and run events record proposals, safety-gate decisions, approvals, rejections, queueing, action transitions, and completion outcomes. Recovery plans and actions are queryable by run and through the paginated recovery-history endpoint; audit events are paginated separately. The API does not expose a claim of tamper-proof storage.

## 9. Isolation controls

- The only execution path implemented is the simulator's in-process `SimulationRecoveryState` profile overlay.
- Recovery actions are stored as catalog IDs and typed effects; no command string, script, URL, or hardware destination is submitted to the executor.
- Imported evidence is rejected for planning and fails the source gate; the executor rechecks simulated-run evidence before an action is applied.
- Do not add spacecraft/ground-station protocols, hardware drivers, or arbitrary outbound command destinations to ASTRA-X.
- Make UI language explicit: “simulation,” “synthetic,” and “virtual action”; never label simulated execution as a real spacecraft command.
- This repository has no configurable real executor to fail startup on; any future executor integration must preserve the simulator-only boundary and add explicit negative-path tests before use.

## 10. Verification and test strategy

- Integration coverage includes blocked/false-positive or unsupported diagnoses, unpermitted actions, distinct-actor human approval, run-scoped simulated execution, objective-based post-action verification, recovery history, and audit persistence.
- Objective-verification tests prove healthy restoration may pass; stable-but-unhealthy telemetry fails; temporary improvement without a stable consecutive window fails; missing telemetry or insufficient baseline is incomplete; and no-improvement conditions fail.
- Continue expanding coverage for autonomous low-risk authorization, stale/imported evidence, concurrent plans, and terminal-run handling as those paths evolve.
- The simulator recovery unit/integration boundary must remain free of non-simulation adapters.
- Perform tabletop review of safety cases and clearly list assumptions/limitations in the final report.

## 11. Safety case claim and limitations

**Claim:** Within the implemented application boundary, recovery plans can only cause bounded state changes in the virtual simulator through an allowlisted adapter, subject to deterministic gates and auditable state transitions.

**Evidence:** fixed action catalog, deterministic plan/approval/execution gates, simulation-only profile-overlay executor, source/run checks, persisted safety/audit events, and the end-to-end simulation test.

**Limitations:** This claim is limited to the tested software build/configuration. It is not a certification, proof of flight safety, validation of a physical spacecraft model, or assurance that synthetic outcomes transfer to real missions.

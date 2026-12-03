#!/usr/bin/env python3
"""Run a seeded ASTRA-X synthetic mission through inference and guarded FDIR."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


SUBSYSTEM = "COMMUNICATION"
FAULT_TYPE = "COMMUNICATION_PACKET_LOSS"
TERMINAL_PLAN_STATUSES = {"VERIFIED", "FAILED", "INCOMPLETE", "BLOCKED", "CANCELLED", "REJECTED"}


class APIError(RuntimeError):
    pass


class APIClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        token: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json", "Authorization": f"Bearer {token or self.token}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(
            f"{self.base_url}/{path.lstrip('/')}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=60) as response:
                payload = response.read()
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise APIError(f"{method} {path} returned HTTP {error.code}: {detail}") from error
        except URLError as error:
            raise APIError(f"{method} {path} could not reach the API: {error.reason}") from error
        except TimeoutError as error:
            raise APIError(f"{method} {path} timed out while waiting for the API.") from error
        try:
            return json.loads(payload) if payload else {}
        except json.JSONDecodeError as error:
            raise APIError(f"{method} {path} returned invalid JSON.") from error


def wait_for_step(api: APIClient, run_id: str, target: int, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = api.request("GET", f"/runs/{run_id}")
        if run.get("status") != "RUNNING":
            raise APIError(
                f"Run {run_id} left RUNNING before step {target}: "
                f"{run.get('status')} at step {run.get('step_index')}."
            )
        if run.get("step_index", -1) >= target:
            return run
        time.sleep(0.1)
    raise APIError(f"Run {run_id} did not reach step {target} within {timeout:g}s.")


def wait_for_plan(api: APIClient, plan_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        plan = api.request("GET", f"/recovery-plans/{plan_id}")
        if plan.get("status") in TERMINAL_PLAN_STATUSES:
            return plan
        time.sleep(0.25)
    raise APIError(f"Recovery plan {plan_id} did not finish verification within {timeout:g}s.")


def require_active_models(api: APIClient) -> dict[str, str]:
    models = api.request("GET", "/models?limit=100").get("items", [])
    required = {"RISK_ESTIMATION", "ANOMALY_DETECTION", "FAULT_CLASSIFICATION"}
    selected: dict[str, str] = {}
    for model in models:
        metadata = model.get("metadata") or {}
        if (
            model.get("status") == "ACTIVE"
            and model.get("task") in required
            and metadata.get("subsystem") == SUBSYSTEM
        ):
            selected.setdefault(model["task"], model["id"])
    missing = sorted(required - selected.keys())
    if missing:
        raise APIError(
            "Active communication models are required for all three inference stages; "
            f"missing: {', '.join(missing)}."
        )
    return selected


def create_scenario(
    api: APIClient,
    spacecraft_id: str,
    profile_id: str,
    seed: int,
    injection_step: int,
) -> dict[str, Any]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return api.request(
        "POST",
        f"/spacecraft/{spacecraft_id}/scenarios",
        {
            "name": f"ASTRA-X seeded communication recovery demo {seed} {stamp}",
            "description": (
                "Synthetic packet-loss scenario for actual registered-model inference and "
                "simulation-only recovery verification."
            ),
            "profile_revision_id": profile_id,
            "seed": seed,
            "step_policy": {"mode": "STEP", "interval_seconds": 0.2, "max_steps": 10000},
            "faults": [
                {
                    "fault_id": f"demo-communication-packet-loss-{seed}",
                    "subsystem": SUBSYSTEM,
                    "metric_key": "packet_delivery_ratio",
                    "fault_type": FAULT_TYPE,
                    "severity": "HIGH",
                    "injection_step": injection_step,
                    "parameters": {"loss_fraction": 0.95},
                    "expected_detection": {
                        "expected_detected": True,
                        "detection_window_steps": 3,
                        "expected_detector": "active-model",
                        "rationale": "Synthetic scenario ground truth; not flight telemetry.",
                    },
                    "ground_truth_labels": ["communication_packet_loss"],
                }
            ],
        },
    )


def run_demo(args: argparse.Namespace) -> dict[str, Any]:
    admin_token = os.environ.get("ADMIN_API_TOKEN", "")
    approver_token = os.environ.get("APPROVER_API_TOKEN", "")
    if not admin_token:
        raise APIError("Set ADMIN_API_TOKEN to the token configured on the API server.")
    if not args.approve_and_execute:
        raise APIError(
            "This workflow can execute only in the virtual simulator. "
            "Pass --approve-and-execute to explicitly authorize the demo action."
        )
    if not approver_token:
        raise APIError("Set a distinct APPROVER_API_TOKEN for independent operator approval.")
    if admin_token == approver_token:
        raise APIError("ADMIN_API_TOKEN and APPROVER_API_TOKEN must be different values.")
    if args.injection_step < 12:
        raise APIError("--injection-step must be at least 12 to preserve a nominal prediction window.")
    if args.injection_step > 9900:
        raise APIError("--injection-step must leave at least 100 steps for recovery verification.")
    if not 0 <= args.seed <= 2**32 - 1:
        raise APIError("--seed must be between 0 and 4294967295.")
    if args.timeout <= 0:
        raise APIError("--timeout must be greater than zero.")

    api = APIClient(args.api_base, admin_token)
    models = require_active_models(api)
    spacecraft_page = api.request("GET", "/spacecraft?limit=50")
    spacecraft = next(
        (item for item in spacecraft_page.get("items", []) if item.get("status") == "ACTIVE"),
        None,
    )
    if spacecraft is None:
        raise APIError("No active spacecraft is available.")

    profiles = api.request("GET", f"/spacecraft/{spacecraft['id']}/profiles?limit=50").get("items", [])
    active_profiles = [profile for profile in profiles if profile.get("status") == "ACTIVE"]
    if not active_profiles:
        raise APIError("No active simulation profile is available.")
    profile = max(active_profiles, key=lambda item: item["revision"])
    profile = api.request("GET", f"/profiles/{profile['id']}")
    if profile.get("source_policy") != "SIMULATED_ONLY":
        raise APIError("The selected profile is not restricted to simulated-only data.")
    if profile.get("fdir_policy", {}).get("operating_mode") != "HUMAN_APPROVED":
        raise APIError("The selected profile must require human-approved recovery.")
    if profile.get("fdir_policy", {}).get("approval_required") is not True:
        raise APIError("The selected profile must require operator approval for recovery.")
    catalog = api.request("GET", "/recovery-policies")
    if catalog.get("execution_scope") != "VIRTUAL_SIMULATOR_ONLY":
        raise APIError("Recovery catalog is not restricted to the virtual simulator.")

    scenario = create_scenario(
        api,
        spacecraft["id"],
        profile["id"],
        args.seed,
        args.injection_step,
    )
    run_response = api.request("POST", f"/scenarios/{scenario['id']}/runs", {})
    run_id = run_response["run_id"]
    try:
        api.request("POST", f"/runs/{run_id}/start", {})
        api.request("PATCH", f"/runs/{run_id}/simulation-speed", {"speed_multiplier": 0.1})
        nominal_run = wait_for_step(api, run_id, 6, args.timeout)
        prediction = api.request(
            "POST",
            f"/intelligence/runs/{run_id}/failure-prediction",
            {"subsystem": SUBSYSTEM, "horizon_steps": 5},
        )
        if prediction.get("status") != "AVAILABLE":
            raise APIError(f"Risk inference was unavailable: {prediction}")

        api.request("PATCH", f"/runs/{run_id}/simulation-speed", {"speed_multiplier": 5})
        fault_run = wait_for_step(api, run_id, args.injection_step + 1, args.timeout)
        api.request("PATCH", f"/runs/{run_id}/simulation-speed", {"speed_multiplier": 0.01})

        anomaly_result = api.request(
            "POST",
            f"/intelligence/runs/{run_id}/anomaly-detection",
            {"subsystem": SUBSYSTEM},
        )
        anomaly_id = (anomaly_result.get("outputs") or {}).get("anomaly_event_id")
        if not anomaly_id or not (anomaly_result.get("outputs", {}).get("anomaly") or {}).get("is_anomaly"):
            raise APIError(f"The active detector did not persist a positive anomaly: {anomaly_result}")

        diagnosis = api.request(
            "POST",
            f"/intelligence/anomalies/{anomaly_id}/diagnosis",
            {},
        )
        diagnosis_id = (diagnosis.get("outputs") or {}).get("diagnosis_id")
        if not diagnosis_id:
            raise APIError(f"Diagnosis was unavailable: {diagnosis}")

        plan = api.request(
            "POST",
            f"/runs/{run_id}/recovery-plans",
            {"anomaly_id": anomaly_id, "diagnosis_id": diagnosis_id},
        )
        if plan.get("status") == "PENDING_APPROVAL":
            plan = api.request(
                "POST",
                f"/recovery-plans/{plan['id']}/approve",
                {"comment": "Independent approval for a simulation-only demonstration."},
                token=approver_token,
            )
        if plan.get("status") == "APPROVED":
            plan = api.request("POST", f"/recovery-plans/{plan['id']}/execute", {})
            api.request("PATCH", f"/runs/{run_id}/simulation-speed", {"speed_multiplier": 5})
            plan = wait_for_plan(api, plan["id"], args.timeout)

        action = (plan.get("actions") or [{}])[0]
        verification = action.get("verification_result") or {}
        final = {
            "workflow_completed": True,
            "synthetic_only": True,
            "scenario": {"id": scenario["id"], "seed": scenario["seed"]},
            "run": {
                "id": run_id,
                "nominal_step": nominal_run.get("step_index"),
                "fault_onset_step": fault_run.get("step_index"),
            },
            "active_model_ids": models,
            "risk_prediction": {
                "id": (prediction.get("outputs") or {}).get("prediction_id"),
                "risk_score": (prediction.get("outputs") or {}).get("risk_score"),
                "horizon_steps": 5,
                "model_version_id": prediction.get("model_version_id"),
            },
            "anomaly": {
                "id": anomaly_id,
                "score": (anomaly_result.get("outputs", {}).get("anomaly") or {}).get("score"),
                "model_version_id": anomaly_result.get("model_version_id"),
            },
            "diagnosis": {
                "id": diagnosis_id,
                "hypotheses": (diagnosis.get("outputs") or {}).get("hypotheses"),
                "model_version_id": diagnosis.get("model_version_id"),
            },
            "recovery": {
                "plan_id": plan.get("id"),
                "status": plan.get("status"),
                "action_id": action.get("action_id"),
                "action_status": action.get("status"),
                "verification": verification,
                "safety_checks": plan.get("safety_checks"),
            },
            "warnings": [
                "Synthetic simulation values are not real spacecraft telemetry or operating thresholds.",
                "Model scores are experimental and do not imply flight validation.",
            ],
        }
        return final
    finally:
        current = api.request("GET", f"/runs/{run_id}")
        if current.get("status") == "RUNNING":
            api.request("POST", f"/runs/{run_id}/stop", {})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--api-base",
        default=os.environ.get("ASTRA_X_API_BASE", "http://localhost:8000/api/v1"),
        help="Versioned API base URL (default: ASTRA_X_API_BASE or localhost:8000/api/v1).",
    )
    parser.add_argument("--seed", type=int, default=26119905, help="Reproducible synthetic scenario seed.")
    parser.add_argument(
        "--injection-step",
        type=int,
        default=40,
        help="Packet-loss injection step; use at least 12 to allow a nominal prediction window.",
    )
    parser.add_argument("--timeout", type=float, default=120.0, help="Maximum wait for run and recovery stages.")
    parser.add_argument(
        "--approve-and-execute",
        action="store_true",
        help="Explicitly approve and execute the allowlisted recovery in the virtual simulator.",
    )
    return parser.parse_args()


def main() -> int:
    try:
        result = run_demo(parse_args())
    except APIError as error:
        print(f"ASTRA-X demo failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

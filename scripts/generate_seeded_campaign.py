#!/usr/bin/env python3
"""Generate a balanced, API-backed synthetic campaign for grouped evaluation."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_e2e_demo import APIClient, APIError


CASE_TEMPLATES: tuple[dict[str, Any] | None, ...] = (
    None,
    {
        "subsystem": "POWER",
        "metric_key": "bus_voltage",
        "fault_type": "SUDDEN_VALUE_CHANGE",
        "parameters": {"delta": -2.0},
    },
    {
        "subsystem": "THERMAL",
        "metric_key": "radiator_temp",
        "fault_type": "SENSOR_DRIFT",
        "parameters": {"drift_per_step": 0.2},
    },
    {
        "subsystem": "COMMUNICATION",
        "metric_key": "packet_delivery_ratio",
        "fault_type": "COMMUNICATION_PACKET_LOSS",
        "parameters": {"loss_fraction": 0.25},
    },
    {
        "subsystem": "PROPULSION",
        "metric_key": "thrust_estimate_n",
        "fault_type": "SENSOR_SPIKE",
        "parameters": {"delta": 0.8},
    },
    {
        "subsystem": "POWER",
        "metric_key": "bus_voltage",
        "fault_type": "STUCK_SENSOR",
        "parameters": {},
    },
    {
        "subsystem": "THERMAL",
        "metric_key": "radiator_temp",
        "fault_type": "SUDDEN_VALUE_CHANGE",
        "parameters": {"delta": 2.0},
    },
    {
        "subsystem": "COMMUNICATION",
        "metric_key": "packet_delivery_ratio",
        "fault_type": "MISSING_TELEMETRY",
        "parameters": {},
    },
    {
        "subsystem": "PROPULSION",
        "metric_key": "thrust_estimate_n",
        "fault_type": "SUDDEN_VALUE_CHANGE",
        "parameters": {"delta": -0.5},
    },
)


def _scenario_fault(seed: int, template: dict[str, Any] | None, injection_step: int) -> list[dict[str, Any]]:
    if template is None:
        return []
    fault_type = template["fault_type"]
    subsystem = template["subsystem"]
    return [
        {
            "fault_id": f"campaign-{fault_type.lower()}-{seed}",
            "subsystem": subsystem,
            "metric_key": template["metric_key"],
            "fault_type": fault_type,
            "severity": "HIGH",
            "injection_step": injection_step,
            "parameters": template["parameters"],
            "expected_detection": {
                "expected_detected": True,
                "detection_window_steps": 3,
                "expected_detector": "campaign-ground-truth",
                "rationale": "Synthetic injected label for held-out research evaluation; not a detection claim.",
            },
            "ground_truth_labels": [fault_type.lower(), subsystem.lower()],
        }
    ]


def _save_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, indent=2, allow_nan=False),
        encoding="utf-8",
    )


def _get_active_configuration(api: APIClient) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    spacecraft_page = api.request("GET", "/spacecraft?limit=100")
    spacecraft = next(
        (item for item in spacecraft_page.get("items", []) if item.get("status") == "ACTIVE"),
        None,
    )
    if spacecraft is None:
        raise APIError("No active spacecraft is available.")

    profile_page = api.request(
        "GET",
        f"/spacecraft/{spacecraft['id']}/profiles?limit=100",
    )
    profiles = [
        item for item in profile_page.get("items", [])
        if item.get("status") == "ACTIVE"
    ]
    if not profiles:
        raise APIError("No active simulation profile is available.")
    profile = api.request("GET", f"/profiles/{max(profiles, key=lambda item: item['revision'])['id']}")

    presets = api.request("GET", "/simulator/presets")
    baseline = next((item for item in presets if item["preset_id"] == "normal_baseline"), None)
    if baseline is None:
        raise APIError("The simulator's normal baseline preset is unavailable.")
    return spacecraft, profile, baseline


def run_campaign(args: argparse.Namespace) -> dict[str, Any]:
    token = os.environ.get("ADMIN_API_TOKEN", "")
    if not token:
        raise APIError("Set ADMIN_API_TOKEN to the token configured on the API server.")
    if args.count < 36 or args.count % len(CASE_TEMPLATES):
        raise APIError(f"--count must be a multiple of {len(CASE_TEMPLATES)} and at least 36.")
    if args.seed_start < 0 or args.seed_start + args.count - 1 > 2**32 - 1:
        raise APIError("--seed-start plus --count must fit the supported 32-bit seed range.")
    if args.timeout <= 0:
        raise APIError("--timeout must be greater than zero.")
    if args.max_steps <= args.injection_step + 5:
        raise APIError("--max-steps must leave at least five post-injection steps.")

    output_path = (
        args.output
        or ROOT / "data" / "processed" / f"seeded_campaign_{args.seed_start}_{args.count}.json"
    ).resolve()
    if output_path.exists():
        raise APIError(f"Refusing to overwrite an existing campaign manifest: {output_path}")

    api = APIClient(args.api_base, token)
    spacecraft, profile, baseline = _get_active_configuration(api)
    existing_seeds: set[str] = set()
    cursor: str | None = None
    while True:
        query = "?limit=100" + (f"&cursor={cursor}" if cursor else "")
        scenario_page = api.request(
            "GET",
            f"/spacecraft/{spacecraft['id']}/scenarios{query}",
        )
        existing_seeds.update(
            str(scenario.get("seed"))
            for scenario in scenario_page.get("items", [])
        )
        cursor = scenario_page.get("next_cursor")
        if not cursor:
            break
    requested_seeds = {
        str(seed)
        for seed in range(args.seed_start, args.seed_start + args.count)
    }
    collisions = sorted(existing_seeds & requested_seeds)
    if collisions:
        raise APIError(f"Campaign seeds already exist on this spacecraft: {', '.join(collisions[:8])}.")

    manifest: dict[str, Any] = {
        "schema_version": "1.0",
        "campaign": "ASTRA-X seeded subsystem fault-stratified run campaign",
        "source_type": "SIMULATED",
        "synthetic_only": True,
        "spacecraft_id": spacecraft["id"],
        "profile_revision_id": profile["id"],
        "seed_start": args.seed_start,
        "run_count_requested": args.count,
        "step_policy": {
            "mode": "STEP",
            "interval_seconds": 1.0,
            "max_steps": args.max_steps,
        },
        "injection_step": args.injection_step,
        "campaign_cases_per_cycle": {
            "NORMAL": 1,
            "POWER": 2,
            "THERMAL": 2,
            "COMMUNICATION": 2,
            "PROPULSION": 2,
        },
        "fault_magnitude_note": (
            "Fault perturbations are reproducible synthetic inputs selected for this research campaign. "
            "They are not real spacecraft thresholds or flight telemetry."
        ),
        "runs": [],
    }
    _save_manifest(output_path, manifest)

    for offset in range(args.count):
        seed = args.seed_start + offset
        template = CASE_TEMPLATES[offset % len(CASE_TEMPLATES)]
        case_name = "NORMAL" if template is None else (
            f"{template['subsystem']}:{template['fault_type']}"
        )
        scenario = api.request(
            "POST",
            f"/spacecraft/{spacecraft['id']}/scenarios",
            {
                "name": f"Seeded campaign {seed} {case_name}",
                "description": (
                    "Reproducible ASTRA-X synthetic campaign run with simulator-ground-truth labels; "
                    "not real flight measurements."
                ),
                "profile_revision_id": profile["id"],
                "seed": seed,
                "step_policy": {
                    "mode": "STEP",
                    "interval_seconds": 1.0,
                    "max_steps": args.max_steps,
                },
                "operating_profile": baseline["operating_profile"],
                "faults": _scenario_fault(seed, template, args.injection_step),
            },
        )
        record = {
            "seed": seed,
            "case": case_name,
            "scenario_id": scenario["id"],
            "faults": scenario.get("faults", []),
            "run_id": None,
            "status": "SCENARIO_CREATED",
        }
        manifest["runs"].append(record)
        _save_manifest(output_path, manifest)

        run = api.request("POST", f"/scenarios/{scenario['id']}/runs", {})
        run_id = run["run_id"]
        record["run_id"] = run_id
        record["status"] = "QUEUED"
        _save_manifest(output_path, manifest)
        try:
            api.request("POST", f"/runs/{run_id}/start", {})
            api.request(
                "PATCH",
                f"/runs/{run_id}/simulation-speed",
                {"speed_multiplier": 50},
            )
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                status_response = api.request("GET", f"/runs/{run_id}")
                record["step_index"] = status_response.get("step_index")
                record["status"] = status_response.get("status")
                if record["status"] == "COMPLETED":
                    break
                if record["status"] not in {"RUNNING", "QUEUED"}:
                    raise APIError(
                        f"Run {run_id} terminated as {record['status']} "
                        f"at step {record['step_index']}."
                    )
                _save_manifest(output_path, manifest)
                time.sleep(1.0)
            else:
                raise APIError(f"Run {run_id} did not complete within {args.timeout:g}s.")
        except APIError as error:
            record["error"] = str(error)
            try:
                current = api.request("GET", f"/runs/{run_id}")
                if current.get("status") in {"RUNNING", "QUEUED", "PAUSED"}:
                    api.request(
                        "POST",
                        f"/runs/{run_id}/stop",
                        {"reason": "SEEDED_CAMPAIGN_ABORTED"},
                    )
            except APIError as stop_error:
                record["cleanup_error"] = str(stop_error)
            _save_manifest(output_path, manifest)
            raise

        record["status"] = status_response["status"]
        record["step_index"] = status_response["step_index"]
        _save_manifest(output_path, manifest)
        print(
            f"{offset + 1}/{args.count} seed={seed} case={case_name} "
            f"run={run_id} status={record['status']} steps={record['step_index']}",
            flush=True,
        )

    manifest["completed_count"] = sum(
        record["status"] == "COMPLETED" for record in manifest["runs"]
    )
    manifest["status"] = (
        "COMPLETED"
        if manifest["completed_count"] == args.count
        else "INCOMPLETE"
    )
    manifest["completed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _save_manifest(output_path, manifest)
    if manifest["status"] != "COMPLETED":
        raise APIError(
            f"Campaign ended with {manifest['completed_count']}/{args.count} completed runs."
        )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate seeded normal/fault runs through the actual ASTRA-X API."
    )
    parser.add_argument("--api-base", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--seed-start", type=int, default=26120000)
    parser.add_argument("--count", type=int, default=36)
    parser.add_argument("--injection-step", type=int, default=15)
    parser.add_argument("--max-steps", type=int, default=40)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )
    args = parser.parse_args()
    try:
        manifest = run_campaign(args)
    except APIError as error:
        print(f"Campaign failed: {error}", file=sys.stderr)
        return 1
    print(f"Campaign manifest: {args.output.resolve()}")
    print(f"Completed runs: {manifest['completed_count']}/{manifest['run_count_requested']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

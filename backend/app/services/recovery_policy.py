from __future__ import annotations

from typing import Any


CATALOG_REVISION = "astra-x-simulation-recovery-v1"

_COMMON_CLASSES = {
    "SENSOR_DRIFT",
    "SENSOR_SPIKE",
    "STUCK_SENSOR",
    "MISSING_TELEMETRY",
    "SUDDEN_VALUE_CHANGE",
    "GRADUAL_DEGRADATION",
}

RECOVERY_ACTIONS: dict[str, dict[str, Any]] = {
    "POWER_SAVE_MODE": {
        "action_id": "POWER_SAVE_MODE",
        "subsystem": "POWER",
        "risk": "LOW",
        "requires_human_approval": False,
        "autonomous_eligible": True,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 5,
        "max_executions_per_run": 2,
        "verification_metric_keys": ["bus_voltage", "battery_charge_pct", "solar_current"],
        "description": "Reduce the synthetic electrical-load profile for this run.",
        "supported_fault_classes": sorted(_COMMON_CLASSES | {"POWER_OUTPUT_DEVIATION", "POWER"}),
        "effect": {"electrical_load": "multiply:0.9"},
    },
    "POWER_SHED_NONCRITICAL_LOAD": {
        "action_id": "POWER_SHED_NONCRITICAL_LOAD",
        "subsystem": "POWER",
        "risk": "MEDIUM",
        "requires_human_approval": True,
        "autonomous_eligible": False,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 5,
        "max_executions_per_run": 1,
        "verification_metric_keys": ["bus_voltage", "battery_charge_pct"],
        "description": "Apply an additional bounded synthetic load reduction.",
        "supported_fault_classes": sorted(_COMMON_CLASSES | {"POWER_OUTPUT_DEVIATION", "POWER"}),
        "effect": {"electrical_load": "multiply:0.75"},
    },
    "THERMAL_BACKUP_COOLING": {
        "action_id": "THERMAL_BACKUP_COOLING",
        "subsystem": "THERMAL",
        "risk": "MEDIUM",
        "requires_human_approval": True,
        "autonomous_eligible": False,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 5,
        "max_executions_per_run": 1,
        "verification_metric_keys": ["radiator_temp", "electronics_temp"],
        "description": "Enable the virtual backup-cooling response in the synthetic model.",
        "supported_fault_classes": sorted(_COMMON_CLASSES | {"THERMAL_RESPONSE_DEVIATION", "THERMAL"}),
        "effect": {"thermal_load": "multiply:0.85", "thermal_bias_c": "subtract:2"},
    },
    "THERMAL_SIMULATED_LOAD_REDUCTION": {
        "action_id": "THERMAL_SIMULATED_LOAD_REDUCTION",
        "subsystem": "THERMAL",
        "risk": "LOW",
        "requires_human_approval": False,
        "autonomous_eligible": True,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 5,
        "max_executions_per_run": 2,
        "verification_metric_keys": ["radiator_temp", "electronics_temp"],
        "description": "Reduce the synthetic thermal-load profile for this run.",
        "supported_fault_classes": sorted(_COMMON_CLASSES | {"THERMAL_RESPONSE_DEVIATION", "THERMAL"}),
        "effect": {"thermal_load": "multiply:0.8"},
    },
    "COMM_REDUNDANT_LINK_SWITCH": {
        "action_id": "COMM_REDUNDANT_LINK_SWITCH",
        "subsystem": "COMMUNICATION",
        "risk": "HIGH",
        "requires_human_approval": True,
        "autonomous_eligible": False,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 5,
        "max_executions_per_run": 1,
        "verification_metric_keys": ["signal_strength_dbm", "packet_delivery_ratio", "latency_ms"],
        "description": "Select the predefined virtual redundant communication path.",
        "supported_fault_classes": sorted(
            _COMMON_CLASSES | {"COMMUNICATION_LINK_DEGRADATION", "COMMUNICATION", "COMMUNICATION_PACKET_LOSS"}
        ),
        "effect": {"communication_link_quality": "set:1.0"},
    },
    "COMMUNICATION_RETRY": {
        "action_id": "COMMUNICATION_RETRY",
        "subsystem": "COMMUNICATION",
        "risk": "LOW",
        "requires_human_approval": False,
        "autonomous_eligible": True,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 5,
        "max_executions_per_run": 2,
        "verification_metric_keys": ["signal_strength_dbm", "packet_delivery_ratio", "latency_ms"],
        "description": "Apply a bounded retry effect to the synthetic communication profile.",
        "supported_fault_classes": sorted(
            _COMMON_CLASSES | {"COMMUNICATION_LINK_DEGRADATION", "COMMUNICATION", "COMMUNICATION_PACKET_LOSS"}
        ),
        "effect": {"communication_link_quality": "add:0.05"},
    },
    "PROPULSION_SIMULATED_ISOLATION": {
        "action_id": "PROPULSION_SIMULATED_ISOLATION",
        "subsystem": "PROPULSION",
        "risk": "HIGH",
        "requires_human_approval": True,
        "autonomous_eligible": False,
        "rollback_supported": False,
        "timeout_seconds": 30,
        "cooldown_steps": 10,
        "max_executions_per_run": 1,
        "verification_metric_keys": ["tank_pressure_kpa", "thrust_estimate_n", "propellant_flow_g_s"],
        "description": "Mark the virtual propulsion subsystem isolated and suppress simulated activity.",
        "supported_fault_classes": sorted(_COMMON_CLASSES | {"PROPULSION_RESPONSE_DEVIATION", "PROPULSION"}),
        "effect": {"propulsion_activity": "set:0.0"},
    },
    "PROPULSION_SIMULATED_SAFE_MODE": {
        "action_id": "PROPULSION_SIMULATED_SAFE_MODE",
        "subsystem": "PROPULSION",
        "risk": "HIGH",
        "requires_human_approval": True,
        "autonomous_eligible": False,
        "rollback_supported": True,
        "timeout_seconds": 30,
        "cooldown_steps": 10,
        "max_executions_per_run": 1,
        "verification_metric_keys": ["tank_pressure_kpa", "thrust_estimate_n", "propellant_flow_g_s"],
        "description": "Reduce virtual propulsion activity to the predefined synthetic safe profile.",
        "supported_fault_classes": sorted(_COMMON_CLASSES | {"PROPULSION_RESPONSE_DEVIATION", "PROPULSION"}),
        "effect": {"propulsion_activity": "min:0.1"},
    },
}

RECOMMENDATION_ORDER = {
    "POWER": ("POWER_SAVE_MODE", "POWER_SHED_NONCRITICAL_LOAD"),
    "THERMAL": ("THERMAL_SIMULATED_LOAD_REDUCTION", "THERMAL_BACKUP_COOLING"),
    "COMMUNICATION": ("COMMUNICATION_RETRY", "COMM_REDUNDANT_LINK_SWITCH"),
    "PROPULSION": ("PROPULSION_SIMULATED_SAFE_MODE", "PROPULSION_SIMULATED_ISOLATION"),
}

_VERIFICATION_OBJECTIVES = {
    "POWER": [
        {"metric_key": "bus_voltage", "direction": "WITHIN_BASELINE_ENVELOPE"},
        {"metric_key": "battery_charge_pct", "direction": "AT_LEAST_BASELINE_MINIMUM"},
        {"metric_key": "solar_current", "direction": "WITHIN_BASELINE_ENVELOPE"},
    ],
    "THERMAL": [
        {"metric_key": "radiator_temp", "direction": "AT_MOST_BASELINE_MAXIMUM"},
        {"metric_key": "electronics_temp", "direction": "AT_MOST_BASELINE_MAXIMUM"},
    ],
    "COMMUNICATION": [
        {"metric_key": "signal_strength_dbm", "direction": "AT_LEAST_BASELINE_MINIMUM"},
        {"metric_key": "packet_delivery_ratio", "direction": "AT_LEAST_BASELINE_MINIMUM"},
        {"metric_key": "latency_ms", "direction": "AT_MOST_BASELINE_MAXIMUM"},
    ],
    "PROPULSION": [
        {"metric_key": "tank_pressure_kpa", "direction": "AT_LEAST_BASELINE_MINIMUM"},
        {"metric_key": "thrust_estimate_n", "direction": "WITHIN_BASELINE_ENVELOPE"},
        {"metric_key": "propellant_flow_g_s", "direction": "WITHIN_BASELINE_ENVELOPE"},
    ],
}

for _action in RECOVERY_ACTIONS.values():
    _action["verification_policy"] = {
        "policy_version": "objective-baseline-v1",
        "minimum_verification_samples": 3,
        "required_consecutive_stable_samples": 3,
        "baseline_minimum_samples": 5,
        "verification_timeout_seconds": _action["timeout_seconds"],
        "safety_preconditions": [
            "The run remains RUNNING and uses its immutable SIMULATED_ONLY profile.",
            "Each applicable objective has valid configured synthetic limits or a sampled pre-injection baseline.",
            "All required telemetry is VALID for every consecutive verification sample.",
        ],
        "failure_conditions": [
            "Any applicable metric violates its configured synthetic condition or pre-injection baseline objective.",
            "Required telemetry is missing, invalid, or lacks enough baseline samples.",
            "The consecutive verification window does not complete before timeout or run termination.",
        ],
        "objectives": [dict(item) for item in _VERIFICATION_OBJECTIVES[_action["subsystem"]]],
    }


def catalog_read() -> list[dict[str, Any]]:
    return [
        {key: value for key, value in action.items() if key != "effect"}
        for action in RECOVERY_ACTIONS.values()
    ]


def recommend_action_ids(subsystem: str, fault_class: str) -> list[str]:
    label = fault_class.strip().upper().replace("-", "_").replace(" ", "_")
    return [
        action_id
        for action_id in RECOMMENDATION_ORDER.get(subsystem, ())
        if label in RECOVERY_ACTIONS[action_id]["supported_fault_classes"]
    ]

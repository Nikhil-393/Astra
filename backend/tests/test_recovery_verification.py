from app.simulator.recovery import evaluate_recovery_window


POLICY = {
    "policy_version": "objective-baseline-v1",
    "minimum_verification_samples": 3,
    "required_consecutive_stable_samples": 3,
    "verification_timeout_seconds": 30,
    "objectives": [
        {"metric_key": "packet_delivery_ratio", "direction": "AT_LEAST_BASELINE_MINIMUM"},
        {"metric_key": "latency_ms", "direction": "AT_MOST_BASELINE_MAXIMUM"},
    ],
}

BASELINES = {
    "packet_delivery_ratio": {
        "configured": True,
        "available": True,
        "direction": "AT_LEAST_BASELINE_MINIMUM",
        "unit": "ratio",
        "source": "PRE_INJECTION_BASELINE",
        "lower_bound": 0.95,
        "upper_bound": 0.99,
    },
    "latency_ms": {
        "configured": True,
        "available": True,
        "direction": "AT_MOST_BASELINE_MAXIMUM",
        "unit": "ms",
        "source": "PRE_INJECTION_BASELINE",
        "lower_bound": 180.0,
        "upper_bound": 240.0,
    },
}


def observations(packet_values, latency_values=None):
    latency_values = latency_values or [200.0] * len(packet_values)
    return [
        {
            "step_index": index,
            "readings": {
                "packet_delivery_ratio": {
                    "value": packet,
                    "quality": "VALID",
                    "sensor_validity": True,
                },
                "latency_ms": {
                    "value": latency,
                    "quality": "VALID",
                    "sensor_validity": True,
                },
            },
        }
        for index, (packet, latency) in enumerate(zip(packet_values, latency_values, strict=True))
    ]


def test_recovery_verifies_all_objectives_when_restored_to_baseline_conditions():
    result = evaluate_recovery_window(
        policy=POLICY,
        baselines=BASELINES,
        baseline_errors=[],
        observations=observations([0.96, 0.97, 0.98], [210.0, 205.0, 215.0]),
    )

    assert result["status"] == "VERIFIED"
    assert all(item["status"] == "VERIFIED" for item in result["objective_results"])


def test_stable_but_unhealthy_telemetry_fails_even_when_variability_is_zero():
    result = evaluate_recovery_window(
        policy=POLICY,
        baselines=BASELINES,
        baseline_errors=[],
        observations=observations([0.05, 0.05, 0.05]),
    )

    assert result["status"] == "FAILED"
    packet_result = next(item for item in result["objective_results"] if item["metric_key"] == "packet_delivery_ratio")
    assert packet_result["out_of_objective_values"] == [0.05, 0.05, 0.05]


def test_temporary_improvement_is_not_verified_without_consecutive_healthy_samples():
    result = evaluate_recovery_window(
        policy=POLICY,
        baselines=BASELINES,
        baseline_errors=[],
        observations=observations([0.96, 0.97, 0.05]),
    )

    assert result["status"] == "FAILED"


def test_missing_or_invalid_required_telemetry_is_incomplete():
    samples = observations([0.96, 0.97, 0.98])
    samples[1]["readings"]["packet_delivery_ratio"]["quality"] = "MISSING"
    samples[1]["readings"]["packet_delivery_ratio"]["sensor_validity"] = False

    result = evaluate_recovery_window(
        policy=POLICY,
        baselines=BASELINES,
        baseline_errors=[],
        observations=samples,
    )

    assert result["status"] == "INCOMPLETE"


def test_recovery_without_improvement_fails_objective_condition():
    result = evaluate_recovery_window(
        policy=POLICY,
        baselines=BASELINES,
        baseline_errors=[],
        observations=observations([0.90, 0.91, 0.92], [260.0, 255.0, 270.0]),
    )

    assert result["status"] == "FAILED"
    assert all(item["status"] == "FAILED" for item in result["objective_results"])


def test_insufficient_pre_fault_baseline_never_verifies():
    unavailable = {
        **BASELINES,
        "packet_delivery_ratio": {
            "configured": True,
            "available": False,
            "reason": "Only two pre-injection samples are available.",
        },
    }

    result = evaluate_recovery_window(
        policy=POLICY,
        baselines=unavailable,
        baseline_errors=["packet_delivery_ratio: baseline unavailable."],
        observations=observations([0.97, 0.97, 0.97]),
    )

    assert result["status"] == "INCOMPLETE"


def test_missing_verification_policy_never_verifies():
    result = evaluate_recovery_window(
        policy=None,
        baselines=BASELINES,
        baseline_errors=[],
        observations=observations([0.97, 0.97, 0.97]),
    )

    assert result["status"] == "INCOMPLETE"


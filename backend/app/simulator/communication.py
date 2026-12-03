import math

from app.simulator.signals import Signal, noise


def generate(step_index: int, elapsed_seconds: float, seed: int | str, profile: dict) -> dict[str, Signal]:
    phase = elapsed_seconds / 120.0
    noise_scale = profile["noise_scale"]
    link_quality = profile["communication_link_quality"]
    return {
        "signal_strength_dbm": Signal(
            -82.0 + 9.0 * link_quality + 2.0 * math.sin(phase)
            + noise(seed, "COMMUNICATION", "signal_strength_dbm", step_index, 0.45 * noise_scale),
            "dBm",
        ),
        "packet_delivery_ratio": Signal(
            min(1.0, max(0.0, 0.96 + 0.035 * link_quality + 0.008 * math.sin(phase)
                + noise(seed, "COMMUNICATION", "packet_delivery_ratio", step_index, 0.004 * noise_scale))),
            "ratio",
        ),
        "latency_ms": Signal(
            180.0 + 110.0 / link_quality + 25.0 * abs(math.sin(phase))
            + noise(seed, "COMMUNICATION", "latency_ms", step_index, 3.0 * noise_scale),
            "ms",
        ),
    }

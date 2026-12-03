import math

from app.simulator.signals import Signal, noise


def generate(step_index: int, elapsed_seconds: float, seed: int | str, profile: dict) -> dict[str, Signal]:
    phase = elapsed_seconds / 240.0
    load = profile["thermal_load"]
    noise_scale = profile["noise_scale"]
    return {
        "radiator_temp": Signal(
            12.0 + 5.0 * load + 1.8 * math.sin(phase) + profile["thermal_bias_c"]
            + noise(seed, "THERMAL", "radiator_temp", step_index, 0.35 * noise_scale),
            "degC",
        ),
        "electronics_temp": Signal(
            18.0 + 7.0 * load + 1.2 * math.sin(phase + 0.4) + profile["thermal_bias_c"]
            + noise(seed, "THERMAL", "electronics_temp", step_index, 0.3 * noise_scale),
            "degC",
        ),
    }

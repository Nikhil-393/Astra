import math

from app.simulator.signals import Signal, noise


def generate(step_index: int, elapsed_seconds: float, seed: int | str, profile: dict) -> dict[str, Signal]:
    phase = elapsed_seconds / 90.0
    activity = profile["propulsion_activity"]
    noise_scale = profile["noise_scale"]
    return {
        "tank_pressure_kpa": Signal(
            1180.0 - 0.08 * activity * step_index + 3.5 * math.sin(phase / 2)
            + noise(seed, "PROPULSION", "tank_pressure_kpa", step_index, 1.0 * noise_scale),
            "kPa",
        ),
        "thrust_estimate_n": Signal(
            0.6 + 1.4 * activity + 0.15 * activity * math.sin(phase)
            + noise(seed, "PROPULSION", "thrust_estimate_n", step_index, 0.025 * noise_scale),
            "N",
        ),
        "propellant_flow_g_s": Signal(
            0.01 + 0.045 * activity + 0.004 * activity * abs(math.sin(phase))
            + noise(seed, "PROPULSION", "propellant_flow_g_s", step_index, 0.001 * noise_scale),
            "g/s",
        ),
    }

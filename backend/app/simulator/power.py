import math

from app.simulator.signals import Signal, noise


def generate(step_index: int, elapsed_seconds: float, seed: int | str, profile: dict) -> dict[str, Signal]:
    phase = elapsed_seconds / 180.0
    noise_scale = profile["noise_scale"]
    load = profile["electrical_load"]
    solar = profile["solar_scale"]
    return {
        "bus_voltage": Signal(
            28.0 - 0.45 * load + 0.25 * math.sin(phase) + noise(seed, "POWER", "bus_voltage", step_index, 0.08 * noise_scale),
            "V",
        ),
        "battery_charge_pct": Signal(
            82.0 - 0.04 * load * step_index + 1.5 * math.sin(phase / 2)
            + noise(seed, "POWER", "battery_charge_pct", step_index, 0.25 * noise_scale),
            "%",
        ),
        "solar_current": Signal(
            4.2 * solar + 0.8 * solar * max(0.0, math.sin(phase))
            + noise(seed, "POWER", "solar_current", step_index, 0.12 * noise_scale),
            "A",
        ),
    }

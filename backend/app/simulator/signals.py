import hashlib
import random
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Signal:
    value: float
    unit: str


def noise(seed: int | str, subsystem: str, metric_key: str, step_index: int, sigma: float) -> float:
    material = f"{type(seed).__name__}:{seed}|{subsystem}|{metric_key}|{step_index}".encode()
    stable_seed = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
    return random.Random(stable_seed).gauss(0.0, sigma)


def seeded_run_seed(seed: int | str, run_id: UUID) -> str:
    return f"{seed}:{run_id}"

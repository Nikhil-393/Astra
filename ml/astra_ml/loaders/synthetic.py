import json
from pathlib import Path
from typing import Any


def load_synthetic_jsonl(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    records = []
    with source.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON Lines record at {source}:{line_number}.") from exc
            if record.get("schema_version") != "1.0":
                raise ValueError(f"Unsupported sample schema version at {source}:{line_number}.")
            if record.get("source_type") != "SIMULATED":
                raise ValueError("Synthetic training loader only accepts SIMULATED records.")
            if not record.get("run_id") or not record.get("features") or "labels" not in record:
                raise ValueError(f"Incomplete synthetic window record at {source}:{line_number}.")
            records.append(record)
    return records

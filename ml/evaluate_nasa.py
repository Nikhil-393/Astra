import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from ml.astra_ml.evaluation import evaluate_nasa_benchmark
from ml.astra_ml.loaders.nasa_smap_msl import load_nasa_smap_msl


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate generic anomaly detection on local NASA SMAP/MSL arrays.")
    parser.add_argument("--root", type=Path, required=True, help="Local dataset directory; no download is performed.")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "processed" / "nasa_smap_msl_evaluation.json")
    parser.add_argument("--random-state", type=int, default=42)
    args = parser.parse_args()
    if args.random_state < 0:
        parser.error("--random-state must be non-negative.")
    result = evaluate_nasa_benchmark(
        load_nasa_smap_msl(args.root),
        random_state=args.random_state,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print(f"Evaluated {result['channel_count']} anonymized benchmark channels.")
    print(f"Results: {args.output}")


if __name__ == "__main__":
    main()

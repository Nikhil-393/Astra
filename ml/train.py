import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db.session import SessionLocal, initialize_database
from app.intelligence.training import train_experiments


def main() -> None:
    parser = argparse.ArgumentParser(description="Train ASTRA-X research models from completed synthetic runs.")
    parser.add_argument("--future-horizon-steps", type=int, default=5)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--include-lstm", action="store_true", help="Run optional PyTorch LSTM experiments.")
    parser.add_argument("--artifact-dir", type=Path, default=None)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "data" / "processed")
    args = parser.parse_args()
    if not 1 <= args.future_horizon_steps <= 10000:
        parser.error("--future-horizon-steps must be between 1 and 10000.")
    if args.random_state < 0:
        parser.error("--random-state must be non-negative.")
    initialize_database()
    with SessionLocal() as db:
        result = train_experiments(
            db,
            artifact_dir=args.artifact_dir,
            results_dir=args.results_dir,
            future_horizon_steps=args.future_horizon_steps,
            random_state=args.random_state,
            include_lstm=args.include_lstm,
        )
    print(f"Experiment {result['experiment_id']}: {result['status']}")
    print(f"Experiment results: {result['result_ref']}")
    print(f"Dataset manifest: {result['dataset_manifest_ref']}")
    for model in result["models"]:
        print(
            f"{model['model_version_id']} {model['task']} "
            f"{model['subsystem']} {model['algorithm']} {model['status']}"
        )


if __name__ == "__main__":
    main()

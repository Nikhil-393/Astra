import hashlib
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import Actor, get_actor, require_roles
from app.db.models import ModelEvaluationRecord, ModelVersion
from app.db.session import get_db
from app.domain.enums import ModelStatus
from app.schemas.common import API_ERROR_RESPONSES, Page
from app.schemas.models import ModelVersionCreate, ModelVersionRead
from app.services.audit import record_audit
from app.services.idempotency import execute_idempotent
from app.services.pagination import page_query

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES)


def verify_artifact(artifact_ref: str, expected_checksum: str) -> str:
    root = Path(get_settings().model_artifact_dir).resolve()
    relative = Path(artifact_ref)
    if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
        raise HTTPException(status_code=422, detail="artifact_ref must be a relative path inside the configured model artifact directory.")
    artifact = (root / relative).resolve()
    if root not in artifact.parents or not artifact.is_file():
        raise HTTPException(status_code=422, detail="Registered model artifact was not found inside the configured artifact directory.")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    if digest.lower() != expected_checksum.lower():
        raise HTTPException(status_code=422, detail="Model artifact checksum does not match the provided checksum.")
    return artifact.relative_to(root).as_posix()


@router.get("/models", response_model=Page[ModelVersionRead])
def list_models(
    task: str | None = Query(default=None, pattern="^(ANOMALY_DETECTION|FAULT_CLASSIFICATION|RISK_ESTIMATION)$"),
    model_status: str | None = Query(default=None, alias="status", pattern="^(REGISTERED|VALIDATED|ACTIVE|RETIRED|REJECTED)$"),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(ModelVersion)
    if task:
        query = query.where(ModelVersion.task == task)
    if model_status:
        query = query.where(ModelVersion.status == model_status)
    return page_query(db, ModelVersion, limit=limit, cursor=cursor, statement=query)


@router.get("/models/{model_version_id}", response_model=ModelVersionRead)
def get_model(model_version_id: UUID, db: Session = Depends(get_db)):
    model = db.get(ModelVersion, model_version_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model version not found.")
    return model


@router.post("/models", response_model=ModelVersionRead, status_code=status.HTTP_201_CREATED)
def register_model(
    body: ModelVersionCreate,
    actor: Actor = Depends(require_roles("RESEARCHER", "ADMIN")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    def operation() -> ModelVersionRead:
        artifact_ref = verify_artifact(body.artifact_ref, body.checksum)
        model = ModelVersion(
            name=body.name.strip(),
            task=body.task.value,
            artifact_ref=artifact_ref,
            checksum=body.checksum.lower(),
            feature_pipeline_version=body.feature_pipeline_version,
            training_dataset_ref=body.training_dataset_ref,
            metrics=body.metrics,
            status=ModelStatus.REGISTERED.value,
            created_by=actor.id,
            metadata_json={"registration_state": "REGISTERED"},
        )
        db.add(model)
        db.flush()
        db.add(
            ModelEvaluationRecord(
                model_version_id=model.id,
                dataset_ref=body.training_dataset_ref,
                split_manifest_ref=body.metrics.get("split_manifest_ref"),
                metrics=body.metrics,
            )
        )
        record_audit(
            db,
            action="MODEL_REGISTERED",
            entity_type="model_version",
            entity_id=model.id,
            actor_id=actor.id,
            details={"task": model.task, "status": model.status, "checksum": model.checksum},
        )
        db.flush()
        return ModelVersionRead.model_validate(model)

    return execute_idempotent(db, key=idempotency_key, actor_scope=f"{actor.id}:models", request_body=body, response_status=201, operation=operation)


@router.post("/models/{model_version_id}/activate", response_model=ModelVersionRead)
def activate_model(
    model_version_id: UUID,
    actor: Actor = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
):
    model = db.get(ModelVersion, model_version_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model version not found.")
    if model.status != ModelStatus.REGISTERED.value:
        raise HTTPException(status_code=409, detail="Only registered model versions may be activated.")
    evaluation = db.scalar(
        select(ModelEvaluationRecord)
        .where(ModelEvaluationRecord.model_version_id == model.id)
        .order_by(ModelEvaluationRecord.created_at.desc())
    )
    if evaluation is None:
        raise HTTPException(status_code=422, detail="Model activation requires a persisted evaluation record.")
    split_manifest = model.metadata_json.get("split_manifest")
    if not isinstance(split_manifest, dict):
        raise HTTPException(status_code=422, detail="Model activation requires a chronological run split manifest.")
    if split_manifest.get("strategy") != "chronological_complete_run_groups":
        raise HTTPException(status_code=422, detail="Model activation requires a chronological complete-run split.")
    run_groups = [
        split_manifest.get("train_run_ids"),
        split_manifest.get("validation_run_ids"),
        split_manifest.get("test_run_ids"),
    ]
    if (
        not all(isinstance(group, list) and all(isinstance(run_id, str) for run_id in group) for group in run_groups)
        or any(not group for group in run_groups)
    ):
        raise HTTPException(status_code=422, detail="Model split manifest must contain three non-empty run groups.")
    train_runs, validation_runs, test_runs = (set(group) for group in run_groups)
    if (
        train_runs & validation_runs
        or train_runs & test_runs
        or validation_runs & test_runs
    ):
        raise HTTPException(status_code=422, detail="Model split manifest must contain three non-empty disjoint run groups.")
    if model.training_data_source_type != "SIMULATED":
        raise HTTPException(status_code=422, detail="Only validated synthetic research models may be activated in this release.")
    verify_artifact(model.artifact_ref, model.checksum)
    model.status = ModelStatus.ACTIVE.value
    model.validated_at = datetime.now(timezone.utc)
    record_audit(
        db,
        action="MODEL_ACTIVATED",
        entity_type="model_version",
        entity_id=model.id,
        actor_id=actor.id,
        details={"task": model.task, "subsystem": model.metadata_json.get("subsystem")},
    )
    db.commit()
    db.refresh(model)
    return model

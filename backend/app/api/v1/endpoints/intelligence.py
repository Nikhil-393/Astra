from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.security import get_actor
from app.db.models import AnomalyEvent, SimulationRun
from app.db.session import get_db
from app.schemas.common import API_ERROR_RESPONSES
from app.schemas.intelligence import (
    AnomalyInferenceRequest,
    DiagnosisInferenceRequest,
    FailurePredictionRequest,
    IntelligenceInferenceResult,
    IntelligenceModelStatus,
)
from app.intelligence.inference import (
    infer_anomaly,
    infer_diagnosis,
    infer_failure_risk,
    intelligence_status,
)

router = APIRouter(dependencies=[Depends(get_actor)], responses=API_ERROR_RESPONSES, tags=["intelligence"])


@router.get("/intelligence/status", response_model=IntelligenceModelStatus)
def get_intelligence_status(db: Session = Depends(get_db)):
    return intelligence_status(db)


@router.post(
    "/intelligence/runs/{run_id}/anomaly-detection",
    response_model=IntelligenceInferenceResult,
)
def detect_anomaly(
    run_id: UUID,
    body: AnomalyInferenceRequest,
    db: Session = Depends(get_db),
):
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    return infer_anomaly(
        db,
        run=run,
        subsystem=body.subsystem.value,
        model_version_id=body.model_version_id,
    )


@router.post(
    "/intelligence/runs/{run_id}/failure-prediction",
    response_model=IntelligenceInferenceResult,
)
def predict_failure(
    run_id: UUID,
    body: FailurePredictionRequest,
    db: Session = Depends(get_db),
):
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Simulation run not found.")
    return infer_failure_risk(
        db,
        run=run,
        subsystem=body.subsystem.value,
        horizon_steps=body.horizon_steps,
        model_version_id=body.model_version_id,
    )


@router.post(
    "/intelligence/anomalies/{anomaly_id}/diagnosis",
    response_model=IntelligenceInferenceResult,
)
def diagnose_anomaly(
    anomaly_id: UUID,
    body: DiagnosisInferenceRequest,
    db: Session = Depends(get_db),
):
    anomaly = db.get(AnomalyEvent, anomaly_id)
    if anomaly is None:
        raise HTTPException(status_code=404, detail="Anomaly event not found.")
    return infer_diagnosis(
        db,
        anomaly=anomaly,
        model_version_id=body.model_version_id,
    )

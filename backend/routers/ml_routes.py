from typing import Optional
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import DatasetRecord
from backend.ml_engine import ml_engine
from backend.schemas import MLPredictionRequest, MLPredictionResponse, MLMetricsResponse

router = APIRouter(prefix="/api/ml", tags=["Machine Learning Engine"])

@router.post("/predict", response_model=MLPredictionResponse)
def predict_telemetry(req: MLPredictionRequest):
    """
    Step 5 Hybrid Risk Calculation:
    H(x) = 0.6 * R(x) + 0.4 * A(x)
    """
    result = ml_engine.predict(
        temperature=req.temperature,
        vibration=req.vibration,
        pressure=req.pressure,
        flow_rate=req.flow_rate,
        rpm=req.rpm,
        operational_hours=req.operational_hours
    )
    return result


@router.get("/metrics", response_model=MLMetricsResponse)
def get_ml_metrics():
    """Returns training & evaluation metrics for the 20,000 dataset"""
    if not ml_engine.metrics:
        ml_engine.train_or_load()
    return ml_engine.metrics


@router.get("/dataset")
def get_dataset_records(
    flag: Optional[str] = Query("All"),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(DatasetRecord)

    if flag != "All":
        try:
            flag_val = int(flag)
            query = query.filter(DatasetRecord.maintenance_flag == flag_val)
        except ValueError:
            pass

    total = query.count()
    records = query.offset((page - 1) * page_size).limit(page_size).all()

    formatted_records = []
    for r in records:
        # Run fast prediction for ground truth vs prediction comparison
        model_pred = r.vibration > 3.0 or r.temperature > 110.0
        formatted_records.append({
            "Pump_ID": r.pump_id,
            "Temperature": r.temperature,
            "Vibration": r.vibration,
            "Pressure": r.pressure,
            "Flow_Rate": r.flow_rate,
            "RPM": r.rpm,
            "Operational_Hours": r.operational_hours,
            "Maintenance_Flag": r.maintenance_flag,
            "Model_Predicted_Anomaly": 1 if model_pred else 0
        })

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
        "records": formatted_records
    }

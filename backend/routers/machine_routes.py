import io
import csv
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import desc

from backend.database import get_db
from backend.models import Machine, MachineReading, MachinePrediction, Alert, AuditLog, User
from backend.schemas import MachineCreate, MachineUpdate, MachineResponse, MachineDetailResponse, ReadingCreate, ReadingResponse
from backend.auth import get_current_user, require_role
from backend.ml_engine import ml_engine
from backend.cache import hybrid_cache

router = APIRouter(prefix="/api/machines", tags=["Machine Management"])

@router.get("", response_model=List[MachineResponse])
def get_machines(
    status_filter: Optional[str] = Query(None, alias="status"),
    type_filter: Optional[str] = Query(None, alias="type"),
    severity_filter: Optional[str] = Query(None, alias="severity"),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Machine)

    if status_filter and status_filter != "All":
        query = query.filter(Machine.status == status_filter)
    if type_filter and type_filter != "All":
        query = query.filter(Machine.type.contains(type_filter))
    if severity_filter and severity_filter != "All":
        if severity_filter == "Critical":
            query = query.filter(Machine.anomaly_score >= 0.70)
        elif severity_filter == "Low":
            query = query.filter(Machine.anomaly_score < 0.40)
    if search:
        search_term = f"%{search}%"
        query = query.filter((Machine.id.ilike(search_term)) | (Machine.name.ilike(search_term)))

    machines = query.all()
    results = []

    for m in machines:
        # Get latest sensor reading for display
        latest = (
            db.query(MachineReading)
            .filter(MachineReading.machine_id == m.id)
            .order_by(desc(MachineReading.timestamp))
            .first()
        )

        # Check hybrid cache score & node stats
        cache_node = None
        for bucket in hybrid_cache.buckets:
            for node in bucket:
                if node.key == m.id:
                    cache_node = node
                    break

        cache_score = cache_node.calculate_hybrid_score() if cache_node else round(0.5 * m.priority + 0.3 * 10 + 0.2 * 8 + 0.1 * 10, 1)
        freq = cache_node.frequency if cache_node else 12
        recency = max(1, int((datetime.utcnow() - (latest.timestamp if latest else m.updated_at)).total_seconds() / 60))

        results.append({
            "id": m.id,
            "name": m.name,
            "type": m.type,
            "line": m.line,
            "status": m.status,
            "temp": latest.temperature if latest else 70.0,
            "vibration": latest.vibration if latest else 2.0,
            "pressure": latest.pressure if latest else 150.0,
            "rpm": latest.rpm if latest else 1500,
            "flow_rate": latest.flow_rate if latest else 10.0,
            "hours": m.operational_hours,
            "anomaly_score": m.anomaly_score,
            "priority": m.priority,
            "storage": m.storage,
            "cache_score": cache_score,
            "frequency": freq,
            "recency_mins": recency,
            "ttl_mins": 60,
            "issue_detected": m.issue_detected,
            "recommendation": m.recommendation
        })

    return results


@router.post("", response_model=MachineResponse)
def create_machine(
    machine_in: MachineCreate,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Check if ID already exists
    existing = db.query(Machine).filter(Machine.id == machine_in.id).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Machine with ID '{machine_in.id}' is already registered."
        )

    # 1. Execute live ML model prediction (Step 5 formula: H(x) = 0.6 R(x) + 0.4 A(x))
    prediction = ml_engine.predict(
        temperature=machine_in.temperature,
        vibration=machine_in.vibration,
        pressure=machine_in.pressure,
        flow_rate=machine_in.flow_rate,
        rpm=machine_in.rpm,
        operational_hours=machine_in.operational_hours
    )

    machine_status = prediction["predicted_status"]
    anomaly_score = prediction["hybrid_risk_score"]
    priority = prediction["priority"]

    # 2. Persist Machine in SQLite
    new_machine = Machine(
        id=machine_in.id,
        name=machine_in.name,
        type=machine_in.type,
        line=machine_in.line,
        status=machine_status,
        anomaly_score=anomaly_score,
        priority=priority,
        operational_hours=machine_in.operational_hours,
        storage="Both",
        issue_detected="Elevated readings detected." if machine_status != "Healthy" else "Nominal telemetry upon commissioning.",
        recommendation=prediction["recommendation"]
    )
    db.add(new_machine)
    db.commit()

    # 3. Store Initial Machine Reading
    reading = MachineReading(
        machine_id=new_machine.id,
        temperature=machine_in.temperature,
        vibration=machine_in.vibration,
        pressure=machine_in.pressure,
        flow_rate=machine_in.flow_rate,
        rpm=machine_in.rpm,
        operational_hours=machine_in.operational_hours,
        timestamp=datetime.utcnow()
    )
    db.add(reading)
    db.commit()

    # 4. Store Prediction History
    pred_record = MachinePrediction(
        machine_id=new_machine.id,
        reading_id=reading.id,
        rf_risk=prediction["rf_risk_probability"],
        if_anomaly=prediction["if_anomaly_score"],
        hybrid_risk=prediction["hybrid_risk_score"],
        priority=prediction["priority"],
        predicted_status=machine_status
    )
    db.add(pred_record)
    db.commit()

    # 5. Insert into In-Memory Hybrid Cache (Algorithm 9: PUT with WAL)
    cache_data = {
        "id": new_machine.id,
        "name": new_machine.name,
        "type": new_machine.type,
        "line": new_machine.line,
        "status": new_machine.status,
        "temp": machine_in.temperature,
        "vibration": machine_in.vibration,
        "pressure": machine_in.pressure,
        "rpm": machine_in.rpm,
        "flow_rate": machine_in.flow_rate,
        "hours": machine_in.operational_hours,
        "anomaly_score": anomaly_score,
        "priority": priority,
        "storage": "Both",
        "issue_detected": new_machine.issue_detected,
        "recommendation": new_machine.recommendation
    }
    cache_node = hybrid_cache.put(new_machine.id, cache_data, priority=priority)

    # 6. If critical anomaly, create automated Alert
    if anomaly_score >= 0.70:
        alert_obj = Alert(
            id=f"ALT-{int(datetime.utcnow().timestamp()) % 9000 + 1000}",
            machine_id=new_machine.id,
            severity="Critical",
            source="AI Model",
            description=f"Automated risk detection: {prediction['recommendation']}",
            timestamp="Just now",
            status="New",
            assigned_to="Unassigned"
        )
        db.add(alert_obj)
        db.commit()

    # Audit log
    audit = AuditLog(
        user_name=current_user.full_name if current_user else "System",
        action="MACHINE_REGISTERED",
        target_type="Machine",
        target_id=new_machine.id,
        details=f"Registered machine {new_machine.id} ({new_machine.name}), Status: {machine_status}"
    )
    db.add(audit)
    db.commit()

    return {
        **cache_data,
        "cache_score": cache_node.calculate_hybrid_score(),
        "frequency": cache_node.frequency,
        "recency_mins": 0,
        "ttl_mins": 60
    }


@router.get("/{id}", response_model=MachineDetailResponse)
def get_machine_detail(id: str, db: Session = Depends(get_db)):
    # Retrieve from Hybrid Cache first (Algorithm 8)
    cached_data, source, latency_ms = hybrid_cache.get(id, db)
    
    if not cached_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine with ID '{id}' was not found in storage."
        )

    # Fetch last 15 historical readings for line charts
    readings = (
        db.query(MachineReading)
        .filter(MachineReading.machine_id == id)
        .order_by(desc(MachineReading.timestamp))
        .limit(15)
        .all()
    )
    readings.reverse()

    # Detailed storage telemetry
    storage_telemetry = {
        "storage_location": cached_data.get("storage", "Both"),
        "retrieved_from": source,
        "retrieval_latency_ms": latency_ms,
        "hybrid_cache_score": cached_data.get("_hybrid_score", 18.5),
        "is_cached": source == "Hybrid Cache",
        "wal_journal_status": "Synced & Committed"
    }

    # Diagnosis
    anomaly_diagnosis = {
        "hybrid_risk_score": cached_data.get("anomaly_score", 0.12),
        "priority_scale_10": cached_data.get("priority", 1.2),
        "condition_summary": cached_data.get("issue_detected", "Nominal telemetry."),
        "actionable_recommendation": cached_data.get("recommendation", "Standard operation cycle.")
    }

    return {
        "machine": cached_data,
        "recent_readings": readings,
        "storage_telemetry": storage_telemetry,
        "anomaly_diagnosis": anomaly_diagnosis
    }


@router.post("/{id}/readings", response_model=ReadingResponse)
def add_sensor_reading(
    id: str,
    reading_in: ReadingCreate,
    db: Session = Depends(get_db)
):
    machine = db.query(Machine).filter(Machine.id == id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine '{id}' not found.")

    # 1. Store Reading (DOES NOT OVERWRITE HISTORICAL READINGS!)
    new_reading = MachineReading(
        machine_id=id,
        temperature=reading_in.temperature,
        vibration=reading_in.vibration,
        pressure=reading_in.pressure,
        flow_rate=reading_in.flow_rate,
        rpm=reading_in.rpm,
        operational_hours=reading_in.operational_hours,
        timestamp=datetime.utcnow()
    )
    db.add(new_reading)
    db.commit()
    db.refresh(new_reading)

    # 2. Run real-time ML prediction: H(x) = 0.6 R(x) + 0.4 A(x)
    prediction = ml_engine.predict(
        temperature=reading_in.temperature,
        vibration=reading_in.vibration,
        pressure=reading_in.pressure,
        flow_rate=reading_in.flow_rate,
        rpm=reading_in.rpm,
        operational_hours=reading_in.operational_hours
    )

    machine.anomaly_score = prediction["hybrid_risk_score"]
    machine.priority = prediction["priority"]
    machine.status = prediction["predicted_status"]
    machine.recommendation = prediction["recommendation"]
    machine.operational_hours = reading_in.operational_hours
    db.commit()

    # 3. Update in Hybrid Cache
    cache_entry = {
        "id": machine.id,
        "name": machine.name,
        "type": machine.type,
        "line": machine.line,
        "status": machine.status,
        "temp": reading_in.temperature,
        "vibration": reading_in.vibration,
        "pressure": reading_in.pressure,
        "rpm": reading_in.rpm,
        "flow_rate": reading_in.flow_rate,
        "hours": reading_in.operational_hours,
        "anomaly_score": machine.anomaly_score,
        "priority": machine.priority,
        "storage": machine.storage,
        "issue_detected": machine.issue_detected,
        "recommendation": machine.recommendation
    }
    hybrid_cache.put(machine.id, cache_entry, priority=machine.priority)

    # 4. Trigger alert if critical anomaly
    if machine.anomaly_score >= 0.70 and machine.status == "Abnormal":
        # Check if an unresolved alert already exists
        existing_alert = (
            db.query(Alert)
            .filter(Alert.machine_id == machine.id, Alert.status != "Resolved")
            .first()
        )
        if not existing_alert:
            new_alert = Alert(
                id=f"ALT-{int(datetime.utcnow().timestamp()) % 9000 + 1000}",
                machine_id=machine.id,
                severity="Critical",
                source="AI Model",
                description=f"Vibration or thermal threshold exceeded: {prediction['recommendation']}",
                timestamp="Just now",
                status="New",
                assigned_to="Unassigned"
            )
            db.add(new_alert)
            db.commit()

    return new_reading


@router.get("/{id}/history")
def get_sensor_history(id: str, db: Session = Depends(get_db)):
    readings = (
        db.query(MachineReading)
        .filter(MachineReading.machine_id == id)
        .order_by(desc(MachineReading.timestamp))
        .limit(20)
        .all()
    )
    readings.reverse()

    return {
        "machine_id": id,
        "timestamps": [r.timestamp.strftime("%H:%M:%S") for r in readings],
        "temperature": [r.temperature for r in readings],
        "vibration": [r.vibration for r in readings],
        "pressure": [r.pressure for r in readings],
        "rpm": [r.rpm for r in readings]
    }


@router.get("/export/csv")
def export_machines_csv(db: Session = Depends(get_db)):
    machines = db.query(Machine).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Machine_ID", "Name", "Type", "Line", "Status",
        "Anomaly_Score", "Priority", "Operational_Hours", "Storage"
    ])

    for m in machines:
        writer.writerow([
            m.id, m.name, m.type, m.line, m.status,
            m.anomaly_score, m.priority, m.operational_hours, m.storage
        ])

    output.seek(0)
    response = StreamingResponse(iter([output.getvalue()]), media_type="text/csv")
    response.headers["Content-Disposition"] = f"attachment; filename=EdgeVault_Fleet_{datetime.now().strftime('%Y%m%d')}.csv"
    return response


@router.delete("/{id}")
def delete_machine(
    id: str,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user and current_user.role != "System Administrator":
        raise HTTPException(status_code=403, detail="Only System Administrators can decommission machines.")

    m = db.query(Machine).filter(Machine.id == id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Machine not found.")

    hybrid_cache.invalidate(id)
    db.delete(m)
    db.commit()
    return {"message": f"Machine {id} successfully decommissioned from persistent storage."}

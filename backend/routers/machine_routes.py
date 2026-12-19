import io
import csv
import json
from datetime import datetime, timedelta, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.orm import Session
from sqlalchemy import desc, text
from sqlalchemy.exc import IntegrityError

from backend.database import get_db, SessionLocal, utc_now
from backend.models import (
    Machine, MachineReading, MachinePrediction, Alert,
    ManualIssueReport, MaintenanceRecord, AuditLog, User
)
from backend.schemas import MachineCreate, MachineUpdate, MachineResponse, MachineDetailResponse, ReadingCreate, ReadingResponse
from backend.auth import get_current_user, require_role
from backend.ml_engine import ml_engine
from backend.cache import (
    hybrid_cache,
    machine_registry,
    _acquire_lock,
    LockAcquireTimeoutError,
    CacheCapacityError,
)
from backend.wal_persistence import kv_encode, now_ms

router = APIRouter(prefix="/api/machines", tags=["Machine Management"])

def _ensure_registry_seeded(db: Session):
    """Populates immutable registry from SQLite if accessed before init_database() ran (e.g., isolated tests)."""
    if len(machine_registry.snapshot()) == 0:
        rows = db.query(Machine.id, Machine.name, Machine.type, Machine.line, Machine.active).all()
        if rows:
            machine_registry.replace_all({
                r.id: {
                    "id": r.id,
                    "name": r.name,
                    "type": r.type,
                    "line": r.line,
                    "active": int(r.active if r.active is not None else 1),
                }
                for r in rows
            })

@router.get("", response_model=List[MachineResponse])
def get_machines(
    status_filter: Optional[str] = Query(None, alias="status"),
    type_filter: Optional[str] = Query(None, alias="type"),
    severity_filter: Optional[str] = Query(None, alias="severity"),
    search: Optional[str] = Query(None),
    include_inactive: bool = Query(False),
    db: Session = Depends(get_db)
):
    query = db.query(Machine)
    if not include_inactive:
        query = query.filter(Machine.active == 1)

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

        # Check hybrid cache score & node stats via O(1) HashMap lookup
        cache_node = hybrid_cache.peek_node(m.id)

        cache_score = cache_node.calculate_hybrid_score() if cache_node else round(0.5 * m.priority + 0.3 * 10 + 0.2 * 8 + 0.1 * 10, 1)
        freq = cache_node.frequency if cache_node else 12
        recency = max(1, int((utc_now() - (latest.timestamp if latest else m.updated_at)).total_seconds() / 60))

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
    # 1. Execute ML prediction outside any storage/registry lock (Req 9)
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
    issue_text = prediction.get("issue_detected") or (
        "Elevated readings detected." if machine_status != "Healthy" else "Nominal telemetry upon commissioning."
    )
    now_dt = utc_now()
    rid = f"{machine_in.id}-{now_ms()}"

    # 2. Serialize admin create with registry_lock (Order #1) and commit SQLite BEFORE atomic registry swap (Req 7)
    try:
        with _acquire_lock(machine_registry._lock, "registry_lock", machine_registry.lock_timeout_sec):
            existing = db.query(Machine).filter(Machine.id == machine_in.id).first()
            if existing:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Machine with ID '{machine_in.id}' is already registered."
                )

            new_m = Machine(
                id=machine_in.id,
                name=machine_in.name,
                type=machine_in.type,
                line=machine_in.line,
                status=machine_status,
                active=1,
                anomaly_score=anomaly_score,
                priority=priority,
                operational_hours=machine_in.operational_hours,
                storage="Both",
                issue_detected=issue_text,
                recommendation=prediction["recommendation"],
                created_at=now_dt,
                updated_at=now_dt,
            )
            db.add(new_m)
            new_r = MachineReading(
                machine_id=machine_in.id,
                temperature=machine_in.temperature,
                vibration=machine_in.vibration,
                pressure=machine_in.pressure,
                flow_rate=machine_in.flow_rate,
                rpm=machine_in.rpm,
                operational_hours=machine_in.operational_hours,
                timestamp=now_dt,
            )
            db.add(new_r)
            db.flush()
            db.add(MachinePrediction(
                machine_id=machine_in.id,
                reading_id=new_r.id,
                rf_risk=prediction["rf_risk_probability"],
                if_anomaly=prediction["if_anomaly_score"],
                hybrid_risk=anomaly_score,
                priority=priority,
                predicted_status=machine_status,
                timestamp=now_dt,
            ))

            if prediction.get("alert_required"):
                alert_severity = prediction.get("alert_severity", "Critical")
                db.add(Alert(
                    id=f"ALT-{int(datetime.now(timezone.utc).timestamp()) % 8999 + 1000}",
                    machine_id=machine_in.id,
                    severity=alert_severity,
                    source="AI Model (Random Forest + Isolation Forest)",
                    description=f"[{machine_status}] {prediction.get('issue_detected', 'Sensor anomaly')} — {prediction['recommendation']}",
                    timestamp="Just now",
                    status="New",
                    assigned_to="Unassigned",
                ))

            db.add(AuditLog(
                user_name=current_user.full_name if current_user else "System",
                action="MACHINE_REGISTERED",
                target_type="Machine",
                target_id=machine_in.id,
                details=f"Registered machine {machine_in.id} ({machine_in.name}), Status: {machine_status}",
            ))
            db.commit()

            # Atomic immutable dict swap only AFTER SQLite commit succeeds
            machine_registry.upsert(machine_in.id, {
                "id": machine_in.id,
                "name": machine_in.name,
                "type": machine_in.type,
                "line": machine_in.line,
                "active": 1,
            })
    except LockAcquireTimeoutError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    # 3. Populate E1 RAM Cache + CRC32 WAL journal (with cache_lock Order #2)
    cache_data = {
        "id": machine_in.id,
        "name": machine_in.name,
        "type": machine_in.type,
        "line": machine_in.line,
        "status": machine_status,
        "temp": machine_in.temperature,
        "vibration": machine_in.vibration,
        "pressure": machine_in.pressure,
        "rpm": machine_in.rpm,
        "flow_rate": machine_in.flow_rate,
        "hours": machine_in.operational_hours,
        "anomaly_score": anomaly_score,
        "priority": priority,
        "storage": "Both",
        "issue_detected": issue_text,
        "recommendation": prediction["recommendation"],
    }
    wal_payload = kv_encode(
        {
            "t": "M",
            "rid": rid,
            "id": machine_in.id,
            "name": machine_in.name,
            "type": machine_in.type,
            "line": machine_in.line,
            "status": machine_status,
            "active": "1",
            "anom": str(anomaly_score),
            "prio": str(priority),
            "hrs": str(machine_in.operational_hours),
            "storage": "Both",
            "issue": issue_text,
            "rec": prediction["recommendation"],
            "temp": str(machine_in.temperature),
            "vib": str(machine_in.vibration),
            "pres": str(machine_in.pressure),
            "flow": str(machine_in.flow_rate),
            "rpm": str(machine_in.rpm),
            "rf": str(prediction["rf_risk_probability"]),
            "if": str(prediction["if_anomaly_score"]),
            "ts_str": now_dt.strftime("%Y-%m-%d %H:%M:%S.%f"),
        }
    )
    try:
        cache_node = hybrid_cache.put(
            machine_in.id,
            cache_data,
            priority=priority,
            persist_payload=wal_payload,
            record_id=rid,
            sync_wait=True,
            verify_active_registry=True,
        )
    except (LockAcquireTimeoutError, CacheCapacityError) as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    return {
        **cache_data,
        "cache_score": cache_node.calculate_hybrid_score(),
        "frequency": cache_node.frequency,
        "recency_mins": 0,
        "ttl_mins": 60,
    }


def _build_machine_detail_response(id: str, cached_data: dict, source: str, latency_ms: float, readings) -> dict:
    cached_data.setdefault("storage", "Both")
    storage_telemetry = {
        "storage_location": cached_data.get("storage", "Both"),
        "retrieved_from": source,
        "retrieval_latency_ms": latency_ms,
        "hybrid_cache_score": cached_data.get("_hybrid_score", 18.5),
        "eviction_priority": cached_data.get("_eviction_priority", 0.5),
        "pstate": cached_data.get("_pstate", "PERSISTED"),
        "hash_bucket": cached_data.get("_bucket", hybrid_cache._hash(id)),
        "is_cached": source == "Hybrid Cache",
        "wal_journal_status": f"Synced & Committed (LSN {hybrid_cache.wal.last_lsn()} / Ckpt {hybrid_cache.db_bridge.checkpoint_lsn()})",
    }
    anomaly_diagnosis = {
        "hybrid_risk_score": cached_data.get("anomaly_score", 0.12),
        "priority_scale_10": cached_data.get("priority", 1.2),
        "condition_summary": cached_data.get("issue_detected", "Nominal telemetry."),
        "actionable_recommendation": cached_data.get("recommendation", "Standard operation cycle."),
    }
    return {
        "machine": cached_data,
        "recent_readings": readings,
        "storage_telemetry": storage_telemetry,
        "anomaly_diagnosis": anomaly_diagnosis,
    }


def _sanitize_machine_dict(cached_data: dict) -> dict:
    return {
        "id": cached_data["id"],
        "name": cached_data.get("name", cached_data["id"]),
        "type": cached_data.get("type", "Centrifugal Pump"),
        "line": cached_data.get("line", "Line A"),
        "status": cached_data.get("status", "Healthy"),
        "temp": cached_data.get("temp", 70.0),
        "vibration": cached_data.get("vibration", 2.0),
        "pressure": cached_data.get("pressure", 150.0),
        "rpm": cached_data.get("rpm", 1500),
        "flow_rate": cached_data.get("flow_rate", 10.0),
        "hours": cached_data.get("hours", 1000.0),
        "anomaly_score": cached_data.get("anomaly_score", 0.1),
        "priority": cached_data.get("priority", 1.0),
        "storage": cached_data.get("storage", "Both"),
        "cache_score": cached_data.get("_hybrid_score", 0.0),
        "frequency": cached_data.get("_frequency", 0),
        "recency_mins": 0,
        "ttl_mins": 60,
        "issue_detected": cached_data.get("issue_detected"),
        "recommendation": cached_data.get("recommendation"),
    }


def _serialize_reading_dict(r: dict) -> dict:
    ts = r.get("timestamp")
    ts_str = ts.isoformat() if isinstance(ts, datetime) else str(ts)
    return {
        "id": r.get("id", 0),
        "machine_id": r.get("machine_id"),
        "temperature": r.get("temperature"),
        "vibration": r.get("vibration"),
        "pressure": r.get("pressure"),
        "flow_rate": r.get("flow_rate"),
        "rpm": r.get("rpm"),
        "operational_hours": r.get("operational_hours"),
        "timestamp": ts_str,
    }


@router.get("/{id}", response_model=MachineDetailResponse)
async def get_machine_detail_route(id: str):
    """Fast async warm-GET route (zero SQLAlchemy/Pydantic re-validation overhead on RAM cache hit)."""
    try:
        cached_data, source, latency_ms = hybrid_cache.get_warm(id)
    except LockAcquireTimeoutError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    if cached_data is not None and isinstance(cached_data.get("_recent_readings"), list):
        readings_json = [
            _serialize_reading_dict(r) if isinstance(r, dict) else r
            for r in cached_data["_recent_readings"]
        ]
        body = _build_machine_detail_response(
            id,
            cached_data,
            source,
            latency_ms,
            readings_json,
        )
        body["machine"] = _sanitize_machine_dict(cached_data)
        return Response(content=json.dumps(body, default=str), media_type="application/json")

    db = SessionLocal()
    try:
        return get_machine_detail(id, db=db)
    finally:
        db.close()


def get_machine_detail(id: str, db: Session = Depends(get_db)):
    # Retrieve from Hybrid Cache first (Algorithm 8)
    try:
        cached_data, source, latency_ms = hybrid_cache.get(id, db)
    except LockAcquireTimeoutError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    if not cached_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine with ID '{id}' was not found in storage."
        )

    # Use cached recent readings on warm cache hit to avoid unnecessary SQLite reads
    cached_recent = cached_data.get("_recent_readings")
    if isinstance(cached_recent, list):
        readings = cached_recent
    else:
        readings = (
            db.query(MachineReading)
            .filter(MachineReading.machine_id == id)
            .order_by(desc(MachineReading.timestamp))
            .limit(15)
            .all()
        )
        readings.reverse()

    return _build_machine_detail_response(id, cached_data, source, latency_ms, readings)


@router.post("/{id}/readings", response_model=ReadingResponse)
def add_sensor_reading(
    id: str,
    reading_in: ReadingCreate,
    db: Session = Depends(get_db)
):
    # 1. Pre-lock & pre-WAL rejection using immutable machine registry (Req 7)
    _ensure_registry_seeded(db)
    reg_entry = machine_registry.get(id)
    if reg_entry is None:
        raise HTTPException(status_code=404, detail=f"Machine '{id}' not found.")
    if int(reg_entry.get("active", 0)) != 1:
        raise HTTPException(status_code=404, detail=f"Machine '{id}' is deleted or inactive.")

    # 2. Validate reading & run ML inference completely off cache_lock and wal.lock (Req 9)
    prediction = ml_engine.predict(
        temperature=reading_in.temperature,
        vibration=reading_in.vibration,
        pressure=reading_in.pressure,
        flow_rate=reading_in.flow_rate,
        rpm=reading_in.rpm,
        operational_hours=reading_in.operational_hours,
    )

    now_dt = utc_now()
    pred_status = prediction["predicted_status"]

    # Invalid / missing / NaN / out-of-range reading -> "unscored", no alert, no model call, no WAL write
    if pred_status == "unscored":
        import math
        def _clean_opt(val):
            if val is None:
                return None
            try:
                f = float(val)
                return None if (math.isnan(f) or math.isinf(f)) else f
            except (TypeError, ValueError):
                return None

        return {
            "id": 0,
            "machine_id": id,
            "temperature": _clean_opt(reading_in.temperature),
            "vibration": _clean_opt(reading_in.vibration),
            "pressure": _clean_opt(reading_in.pressure),
            "flow_rate": _clean_opt(reading_in.flow_rate),
            "rpm": _clean_opt(reading_in.rpm),
            "operational_hours": _clean_opt(reading_in.operational_hours),
            "timestamp": now_dt,
            "machine_status": "unscored",
            "hybrid_risk_score": 0.0,
            "priority": 0.0,
            "rf_risk_probability": 0.0,
            "if_anomaly_score": 0.0,
            "recommendation": prediction["recommendation"],
            "issue_detected": prediction["issue_detected"],
            "alert_created": False,
            "alert_id": None,
            "alert_required": False,
            "alert_severity": None,
            "predicted_status": "unscored",
            "fallback_used": False,
            "fallback_reason": None,
        }

    rid = f"{id}-{now_ms()}"
    hybrid_risk = prediction["hybrid_risk_score"]
    priority = prediction["priority"]

    # 3. RAM-FIRST Write + Re-check active registry under cache_lock before WAL enqueue (Req 5 & 7)
    existing_node = hybrid_cache.peek_node(id)
    prev_recent = list(existing_node.value.get("_recent_readings", [])) if (existing_node and isinstance(existing_node.value.get("_recent_readings"), list)) else []
    new_reading_dict = {
        "id": 0,
        "machine_id": id,
        "temperature": reading_in.temperature,
        "vibration": reading_in.vibration,
        "pressure": reading_in.pressure,
        "flow_rate": reading_in.flow_rate,
        "rpm": reading_in.rpm,
        "operational_hours": reading_in.operational_hours,
        "timestamp": now_dt,
    }
    prev_recent.append(new_reading_dict)
    cache_entry = {
        "id": id,
        "name": reg_entry.get("name", id),
        "type": reg_entry.get("type", "Centrifugal Pump"),
        "line": reg_entry.get("line", "Line A"),
        "status": pred_status,
        "temp": reading_in.temperature,
        "vibration": reading_in.vibration,
        "pressure": reading_in.pressure,
        "rpm": reading_in.rpm,
        "flow_rate": reading_in.flow_rate,
        "hours": reading_in.operational_hours,
        "anomaly_score": hybrid_risk,
        "priority": priority,
        "storage": "Both",
        "issue_detected": prediction["issue_detected"],
        "recommendation": prediction["recommendation"],
        "_recent_readings": prev_recent[-15:],
    }
    wal_payload = kv_encode(
        {
            "t": "R",
            "rid": rid,
            "mid": id,
            "temp": str(reading_in.temperature),
            "vib": str(reading_in.vibration),
            "pres": str(reading_in.pressure),
            "flow": str(reading_in.flow_rate),
            "rpm": str(reading_in.rpm),
            "hrs": str(reading_in.operational_hours),
            "status": pred_status,
            "anom": str(hybrid_risk),
            "prio": str(priority),
            "issue": prediction["issue_detected"],
            "rec": prediction["recommendation"],
            "rf": str(prediction["rf_risk_probability"]),
            "if": str(prediction["if_anomaly_score"]),
            "ts_str": now_dt.strftime("%Y-%m-%d %H:%M:%S.%f"),
        }
    )
    try:
        hybrid_cache.put(
            id,
            cache_entry,
            priority=priority,
            persist_payload=wal_payload,
            record_id=rid,
            sync_wait=True,
            verify_active_registry=True,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Machine '{id}' was deleted or deactivated concurrently.")
    except (LockAcquireTimeoutError, CacheCapacityError) as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    db.expire_all()

    latest_reading = (
        db.query(MachineReading)
        .filter(MachineReading.machine_id == id)
        .order_by(desc(MachineReading.id))
        .first()
    )

    # 4. Trigger automated alert if ML or rule fallback requires alert
    alert_created = False
    alert_id = None
    if prediction.get("alert_required"):
        machine_row = db.query(Machine).filter(Machine.id == id, Machine.active == 1).first()
        if machine_row:
            existing_alert = (
                db.query(Alert)
                .filter(Alert.machine_id == id, Alert.status != "Resolved")
                .first()
            )
            if not existing_alert:
                alert_id = f"ALT-{int(datetime.now(timezone.utc).timestamp()) % 8999 + 1000}"
                new_alert = Alert(
                    id=alert_id,
                    machine_id=id,
                    severity=prediction.get("alert_severity", "Warning"),
                    source="Rule Threshold Fallback" if prediction.get("fallback_used") else "AI Model (Random Forest + Isolation Forest)",
                    description=f"[{pred_status}] {prediction.get('issue_detected', 'Sensor deviation')} — {prediction['recommendation']}",
                    timestamp="Just now",
                    status="New",
                    assigned_to="Unassigned",
                )
                db.add(new_alert)
                db.commit()
                alert_created = True
            else:
                alert_id = existing_alert.id
                if prediction.get("alert_severity") == "Critical" and existing_alert.severity != "Critical":
                    existing_alert.severity = "Critical"
                    existing_alert.description = f"[{pred_status}] {prediction.get('issue_detected')} — {prediction['recommendation']}"
                    db.commit()
                    alert_created = True

    return {
        "id": latest_reading.id if latest_reading else 0,
        "machine_id": id,
        "temperature": reading_in.temperature,
        "vibration": reading_in.vibration,
        "pressure": reading_in.pressure,
        "flow_rate": reading_in.flow_rate,
        "rpm": reading_in.rpm,
        "operational_hours": reading_in.operational_hours,
        "timestamp": latest_reading.timestamp if latest_reading else now_dt,
        "machine_status": pred_status,
        "hybrid_risk_score": hybrid_risk,
        "priority": priority,
        "rf_risk_probability": prediction["rf_risk_probability"],
        "if_anomaly_score": prediction["if_anomaly_score"],
        "recommendation": prediction["recommendation"],
        "issue_detected": prediction["issue_detected"],
        "alert_created": alert_created,
        "alert_id": alert_id,
        "alert_required": prediction.get("alert_required", False),
        "alert_severity": prediction.get("alert_severity"),
        "predicted_status": pred_status,
        "fallback_used": prediction.get("fallback_used", False),
        "fallback_reason": prediction.get("fallback_reason"),
    }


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
    hard: bool = Query(False, description="Soft delete (active=0) by default; hard=true deletes child rows first in one transaction."),
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if current_user and current_user.role != "System Administrator":
        raise HTTPException(status_code=403, detail="Only System Administrators can decommission machines.")

    try:
        with _acquire_lock(machine_registry._lock, "registry_lock", machine_registry.lock_timeout_sec):
            m = db.query(Machine).filter(Machine.id == id).first()
            if not m:
                raise HTTPException(status_code=404, detail="Machine not found.")

            db.execute(text("PRAGMA foreign_keys=ON;"))
            try:
                if hard:
                    # Hard delete: child rows first in explicit order inside one transaction
                    db.query(Alert).filter(Alert.machine_id == id).delete(synchronize_session=False)
                    db.query(ManualIssueReport).filter(ManualIssueReport.machine_id == id).delete(synchronize_session=False)
                    db.query(MaintenanceRecord).filter(MaintenanceRecord.machine_id == id).delete(synchronize_session=False)
                    db.query(MachinePrediction).filter(MachinePrediction.machine_id == id).delete(synchronize_session=False)
                    db.query(MachineReading).filter(MachineReading.machine_id == id).delete(synchronize_session=False)
                    db.delete(m)
                    action_name = "MACHINE_HARD_DELETED"
                else:
                    # Preferred soft delete (active=0)
                    m.active = 0
                    m.status = "Offline"
                    m.updated_at = utc_now()
                    action_name = "MACHINE_SOFT_DELETED"

                db.add(AuditLog(
                    user_name=current_user.full_name if current_user else "System",
                    action=action_name,
                    target_type="Machine",
                    target_id=id,
                    details=f"Decommissioned machine {id} ({'hard' if hard else 'soft'})",
                ))
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Foreign key violation during machine delete; transaction rolled back: {exc}"
                )

            # Atomic immutable registry update after SQLite commit
            if hard:
                machine_registry.remove(id)
            else:
                machine_registry.deactivate(id)
    except LockAcquireTimeoutError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    # Write DEL WAL record and remove cache entry
    hybrid_cache.delete_with_wal(id, hard=hard, sync_wait=True)
    return {
        "message": f"Machine {id} successfully decommissioned ({'hard delete' if hard else 'soft delete active=0'}).",
        "mode": "hard" if hard else "soft",
        "id": id,
    }

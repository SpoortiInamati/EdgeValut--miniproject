import uuid
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import desc

from backend.database import get_db
from backend.models import Alert, ManualIssueReport, Machine, User, AuditLog
from backend.schemas import AlertResponse, AlertCreate, ManualIssueCreate, ManualIssueResponse
from backend.auth import get_current_user

router = APIRouter(prefix="/api/alerts", tags=["Alerts & Manual Issue Reporting"])

@router.get("", response_model=List[AlertResponse])
def get_alerts(
    severity: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    source: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Alert).order_by(desc(Alert.created_at))

    if severity and severity != "All":
        query = query.filter(Alert.severity == severity)
    if status_filter and status_filter != "All":
        query = query.filter(Alert.status == status_filter)
    if source and source != "All":
        query = query.filter(Alert.source == source)

    alerts = query.all()
    results = []

    for a in alerts:
        machine = db.query(Machine).filter(Machine.id == a.machine_id).first()
        results.append({
            "id": a.id,
            "machine_id": a.machine_id,
            "machine_name": machine.name if machine else a.machine_id,
            "severity": a.severity,
            "source": a.source,
            "description": a.description,
            "timestamp": a.timestamp,
            "status": a.status,
            "assigned_to": a.assigned_to,
            "notes": a.notes
        })

    return results


@router.post("/manual-report", response_model=ManualIssueResponse)
def report_undetected_issue(
    issue_in: ManualIssueCreate,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Step 9: Manual Issue Reporting
    Explicitly tags the issue as "Manually Reported - Not Detected by Model".
    Does NOT modify the ML dataset training file.
    """
    machine = db.query(Machine).filter(Machine.id == issue_in.machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine '{issue_in.machine_id}' not found.")

    reporter_name = current_user.full_name if current_user else "Floor Operator (Avery Morgan)"
    reporter_id = current_user.employee_id if current_user else "EV-2048"

    # 1. Store in ManualIssueReports table
    manual_report = ManualIssueReport(
        machine_id=issue_in.machine_id,
        issue_category=issue_in.issue_category,
        symptoms=issue_in.symptoms,
        severity=issue_in.severity,
        description=issue_in.description,
        reporter_id=reporter_id,
        reporter_name=reporter_name,
        status="Under Investigation",
        timestamp=datetime.utcnow()
    )
    db.add(manual_report)
    db.commit()
    db.refresh(manual_report)

    # 2. Automatically dispatch to Alert Queue with REQUIRED SOURCE LABEL
    alert_id = f"ALT-{uuid.uuid4().hex[:6].upper()}"
    new_alert = Alert(
        id=alert_id,
        machine_id=issue_in.machine_id,
        severity=issue_in.severity,
        source="Manually Reported - Not Detected by Model",
        description=f"[{issue_in.issue_category}] {issue_in.description}",
        timestamp="Just now",
        status="New",
        assigned_to="Unassigned",
        notes=f"Reported manually by {reporter_name} ({reporter_id})."
    )
    db.add(new_alert)

    # If Critical or High severity, adjust machine health
    if issue_in.severity in ["Critical", "High"] and machine.status == "Healthy":
        machine.status = "Abnormal"
        machine.anomaly_score = max(machine.anomaly_score, 0.72)
        machine.priority = max(machine.priority, 7.2)

    db.commit()

    # Audit log
    audit = AuditLog(
        user_name=reporter_name,
        action="MANUAL_ISSUE_REPORTED",
        target_type="Machine",
        target_id=machine.id,
        details=f"Reported undetected issue: {issue_in.issue_category} (Severity: {issue_in.severity})"
    )
    db.add(audit)
    db.commit()

    return manual_report


@router.put("/{id}/acknowledge")
def acknowledge_alert(
    id: str,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    alert = db.query(Alert).filter(Alert.id == id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")

    alert.status = "Acknowledged"
    if current_user and alert.assigned_to == "Unassigned":
        alert.assigned_to = current_user.full_name
    db.commit()
    return {"message": f"Alert {id} acknowledged.", "status": "Acknowledged"}


@router.put("/{id}/resolve")
def resolve_alert(
    id: str,
    notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    alert = db.query(Alert).filter(Alert.id == id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")

    alert.status = "Resolved"
    alert.resolved_at = datetime.utcnow()
    if notes:
        alert.notes = (alert.notes or "") + f" | Resolution: {notes}"
    db.commit()
    return {"message": f"Alert {id} marked as resolved.", "status": "Resolved"}


@router.put("/{id}/assign")
def assign_alert(
    id: str,
    engineer_name: str = Query(...),
    db: Session = Depends(get_db)
):
    alert = db.query(Alert).filter(Alert.id == id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")

    alert.assigned_to = engineer_name
    alert.status = "In Review"
    db.commit()
    return {"message": f"Alert {id} assigned to {engineer_name}.", "status": "In Review"}

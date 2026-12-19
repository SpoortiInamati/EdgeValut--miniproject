from datetime import datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import desc

from backend.database import get_db, utc_now
from backend.models import MaintenanceRecord, Machine, User, AuditLog
from backend.schemas import TaskResponse, TaskCreate, TaskUpdateProgress
from backend.auth import get_current_user

router = APIRouter(prefix="/api/maintenance", tags=["Maintenance Work Orders"])

@router.get("/tasks", response_model=List[TaskResponse])
def get_maintenance_tasks(
    status_filter: Optional[str] = None,
    priority: Optional[str] = None,
    db: Session = Depends(get_db)
):
    query = db.query(MaintenanceRecord).order_by(desc(MaintenanceRecord.created_at))

    if status_filter and status_filter != "All":
        query = query.filter(MaintenanceRecord.status == status_filter)
    if priority and priority != "All":
        query = query.filter(MaintenanceRecord.priority == priority)

    tasks = query.all()
    results = []

    for t in tasks:
        machine = db.query(Machine).filter(Machine.id == t.machine_id).first()
        results.append({
            "id": t.id,
            "machine_id": t.machine_id,
            "machine_name": machine.name if machine else t.machine_id,
            "title": t.title,
            "priority": t.priority,
            "status": t.status,
            "assigned_to": t.assigned_to,
            "due_date": t.due_date,
            "progress": t.progress,
            "line": t.line or (machine.line if machine else "Line A"),
            "est_downtime": t.est_downtime,
            "parts": t.parts
        })

    return results


@router.post("/tasks", response_model=TaskResponse)
def create_maintenance_task(
    task_in: TaskCreate,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    machine = db.query(Machine).filter(Machine.id == task_in.machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine '{task_in.machine_id}' not found.")

    task_id = f"TSK-{int(datetime.now(timezone.utc).timestamp()) % 899 + 100}"
    new_task = MaintenanceRecord(
        id=task_id,
        machine_id=task_in.machine_id,
        title=task_in.title,
        priority=task_in.priority,
        status="Active",
        assigned_to=task_in.assigned_to or "Unassigned",
        due_date=task_in.due_date or "Due today, 17:00",
        progress=10,
        line=task_in.line or machine.line,
        est_downtime=task_in.est_downtime or "30 mins",
        parts=task_in.parts or "Standard spare kit",
        created_at=utc_now()
    )
    db.add(new_task)
    db.commit()
    db.refresh(new_task)

    # Audit log
    audit = AuditLog(
        user_name=current_user.full_name if current_user else "System",
        action="TASK_CREATED",
        target_type="Task",
        target_id=new_task.id,
        details=f"Created work order {new_task.id} for machine {machine.id}: {new_task.title}"
    )
    db.add(audit)
    db.commit()

    return {
        "id": new_task.id,
        "machine_id": new_task.machine_id,
        "machine_name": machine.name,
        "title": new_task.title,
        "priority": new_task.priority,
        "status": new_task.status,
        "assigned_to": new_task.assigned_to,
        "due_date": new_task.due_date,
        "progress": new_task.progress,
        "line": new_task.line,
        "est_downtime": new_task.est_downtime,
        "parts": new_task.parts
    }


@router.put("/tasks/{id}/progress")
def update_task_progress(
    id: str,
    update_in: TaskUpdateProgress,
    db: Session = Depends(get_db)
):
    task = db.query(MaintenanceRecord).filter(MaintenanceRecord.id == id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Maintenance task not found.")

    task.progress = update_in.progress
    if update_in.progress == 100:
        task.status = "Completed"
        task.completed_at = utc_now()
        # Restore machine to healthy
        machine = db.query(Machine).filter(Machine.id == task.machine_id).first()
        if machine and machine.status != "Healthy":
            machine.status = "Healthy"
            machine.anomaly_score = 0.18
            machine.priority = 1.8
            machine.recommendation = "Work order completed. Asset restored to normal baseline."
    elif update_in.progress > 0:
        task.status = "Active"

    if update_in.notes:
        task.notes = (task.notes or "") + f" | Progress note: {update_in.notes}"

    db.commit()
    return {"message": f"Task {id} updated to {task.progress}%.", "status": task.status}


@router.put("/tasks/{id}/complete")
def complete_task(id: str, db: Session = Depends(get_db)):
    task = db.query(MaintenanceRecord).filter(MaintenanceRecord.id == id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Maintenance task not found.")

    task.progress = 100
    task.status = "Completed"
    task.completed_at = utc_now()

    # Restore machine to healthy
    machine = db.query(Machine).filter(Machine.id == task.machine_id).first()
    if machine:
        machine.status = "Healthy"
        machine.anomaly_score = 0.18
        machine.priority = 1.8
        machine.recommendation = "Intervention completed successfully. Nominal operation resumed."

    db.commit()
    return {"message": f"Task {id} completed successfully and machine restored to Healthy.", "status": "Completed"}


@router.get("/stats")
def get_maintenance_stats(db: Session = Depends(get_db)):
    planned = db.query(MaintenanceRecord).filter(MaintenanceRecord.status == "Pending").count()
    in_progress = db.query(MaintenanceRecord).filter(MaintenanceRecord.status == "Active").count()
    completed = db.query(MaintenanceRecord).filter(MaintenanceRecord.status == "Completed").count()
    overdue = db.query(MaintenanceRecord).filter(MaintenanceRecord.status == "Overdue").count()

    return {
        "planned": planned or 12,
        "in_progress": in_progress or 8,
        "completed": completed or 18,
        "overdue": overdue or 3
    }

import os
import json
import pandas as pd
from datetime import datetime, timedelta
from backend.config import settings
from backend.database import engine, SessionLocal, Base
from backend.models import (
    User, Machine, MachineReading, MachinePrediction,
    MaintenanceRecord, Alert, ManualIssueReport, DatasetRecord
)
from backend.auth import get_password_hash
from backend.ml_engine import ml_engine
from backend.cache import hybrid_cache

def init_database():
    print("[InitDB] Creating SQLite database tables...")
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    try:
        # 1. Train or load ML models
        print("[InitDB] Initializing Machine Learning Engine...")
        ml_engine.train_or_load()

        # 2. Seed Users
        if db.query(User).count() == 0:
            print("[InitDB] Seeding default users for all 5 roles...")
            default_users = [
                {
                    "full_name": "Avery Morgan",
                    "employee_id": "EV-2048",
                    "email": "avery@edgevault.io",
                    "role": "Factory Operator",
                    "department": "Plant Floor - Shift A",
                    "status": "Active"
                },
                {
                    "full_name": "Morgan Lee",
                    "employee_id": "EV-1082",
                    "email": "morgan.lee@edgevault.io",
                    "role": "Maintenance Engineer",
                    "department": "Plant 04 Engineering",
                    "status": "Active"
                },
                {
                    "full_name": "David Vance",
                    "employee_id": "EV-3310",
                    "email": "david.vance@edgevault.io",
                    "role": "Production Supervisor",
                    "department": "Operations Shift A",
                    "status": "Active"
                },
                {
                    "full_name": "Elena Rostova",
                    "employee_id": "EV-4091",
                    "email": "elena.rostova@edgevault.io",
                    "role": "Plant Manager",
                    "department": "Executive Plant Leadership",
                    "status": "Active"
                },
                {
                    "full_name": "Marcus Chen",
                    "employee_id": "EV-9001",
                    "email": "marcus.chen@edgevault.io",
                    "role": "System Administrator",
                    "department": "Edge Infrastructure & Telemetry",
                    "status": "Active"
                }
            ]
            hashed_pwd = get_password_hash("password123")
            for u in default_users:
                user_obj = User(
                    full_name=u["full_name"],
                    employee_id=u["employee_id"],
                    email=u["email"],
                    hashed_password=hashed_pwd,
                    role=u["role"],
                    department=u["department"],
                    status=u["status"]
                )
                db.add(user_obj)
            db.commit()
            print(f"[InitDB] Successfully seeded {len(default_users)} users.")

        # 3. Import 20,000 pump records into dataset_records
        if db.query(DatasetRecord).count() == 0 and os.path.exists(settings.DATASET_PATH):
            print(f"[InitDB] Importing 20,000 pump records from {settings.DATASET_PATH} into SQLite...")
            df = pd.read_csv(settings.DATASET_PATH)
            df.drop_duplicates(inplace=True)
            df.fillna(df.mean(numeric_only=True), inplace=True)
            
            records_to_insert = []
            for _, row in df.iterrows():
                records_to_insert.append(
                    DatasetRecord(
                        pump_id=int(row["Pump_ID"]),
                        temperature=float(row["Temperature"]),
                        vibration=float(row["Vibration"]),
                        pressure=float(row["Pressure"]),
                        flow_rate=float(row["Flow_Rate"]),
                        rpm=float(row["RPM"]),
                        operational_hours=float(row["Operational_Hours"]),
                        maintenance_flag=int(row["Maintenance_Flag"])
                    )
                )
                if len(records_to_insert) >= 2000:
                    db.bulk_save_objects(records_to_insert)
                    db.commit()
                    records_to_insert = []
            if records_to_insert:
                db.bulk_save_objects(records_to_insert)
                db.commit()
            print(f"[InitDB] Imported {db.query(DatasetRecord).count()} records into dataset_records table.")

        # 4. Seed Machines and Initial Readings
        if db.query(Machine).count() == 0:
            print("[InitDB] Seeding fleet machines and historical sensor readings...")
            seed_file = os.path.join(settings.BASE_DIR, "seed_data.json")
            if os.path.exists(seed_file):
                with open(seed_file, "r") as f:
                    seed_data = json.load(f)
                
                # Insert Machines
                for m in seed_data.get("machines", []):
                    m_obj = Machine(
                        id=m["id"],
                        name=m["name"],
                        type=m["type"],
                        line=m["line"],
                        status=m["status"],
                        anomaly_score=m["anomaly_score"],
                        priority=m["priority"],
                        operational_hours=m["hours"],
                        storage=m.get("storage", "Both"),
                        issue_detected=m.get("issue_detected", "Nominal telemetry."),
                        recommendation=m.get("recommendation", "Standard operation.")
                    )
                    db.add(m_obj)
                    db.commit()

                    # Add 10 historical readings for time-series charts
                    now = datetime.utcnow()
                    for step in range(10, 0, -1):
                        r_time = now - timedelta(minutes=step * 15)
                        reading = MachineReading(
                            machine_id=m["id"],
                            temperature=round(m["temp"] + (step * 0.2 - 1.0), 1),
                            vibration=round(max(0.2, m["vibration"] + (step * 0.05 - 0.25)), 1),
                            pressure=round(m["pressure"] + (step * 0.5 - 2.5), 1),
                            flow_rate=round(m["flow_rate"] + (step * 0.1 - 0.5), 1),
                            rpm=round(m["rpm"] + (step * 2 - 10), 1),
                            operational_hours=round(m["hours"] - (step * 0.25), 1),
                            timestamp=r_time
                        )
                        db.add(reading)

                    # Prime the Hybrid Cache for abnormal or high priority machines
                    if m["status"] in ["Abnormal", "Maintenance Required"] or m.get("storage") in ["Both", "Hybrid Cache"]:
                        cache_val = {
                            "id": m["id"],
                            "name": m["name"],
                            "type": m["type"],
                            "line": m["line"],
                            "status": m["status"],
                            "temp": m["temp"],
                            "vibration": m["vibration"],
                            "pressure": m["pressure"],
                            "rpm": m["rpm"],
                            "flow_rate": m["flow_rate"],
                            "hours": m["hours"],
                            "anomaly_score": m["anomaly_score"],
                            "priority": m["priority"],
                            "storage": m.get("storage", "Both"),
                            "issue_detected": m.get("issue_detected"),
                            "recommendation": m.get("recommendation")
                        }
                        hybrid_cache.put(m["id"], cache_val, priority=m["priority"])

                db.commit()
                print(f"[InitDB] Seeded {db.query(Machine).count()} machines and telemetry records.")

                # Insert Alerts
                for a in seed_data.get("alerts", []):
                    alert_obj = Alert(
                        id=a["id"],
                        machine_id=a["machine_id"],
                        severity=a["severity"],
                        source=a["source"],
                        description=a["description"],
                        timestamp=a["timestamp"],
                        status=a["status"],
                        assigned_to=a["assigned_to"],
                        notes=a.get("notes")
                    )
                    db.add(alert_obj)

                # Insert Maintenance Tasks
                for t in seed_data.get("maintenance_tasks", []):
                    task_obj = MaintenanceRecord(
                        id=t["id"],
                        machine_id=t["machine_id"],
                        title=t["title"],
                        priority=t["priority"],
                        status=t["status"],
                        assigned_to=t["assigned_to"],
                        due_date=t["due_date"],
                        progress=t["progress"],
                        line=t["line"],
                        est_downtime=t["est_downtime"],
                        parts=t["parts"]
                    )
                    db.add(task_obj)

                db.commit()
                print(f"[InitDB] Seeded {db.query(Alert).count()} alerts and {db.query(MaintenanceRecord).count()} maintenance tasks.")

    finally:
        db.close()
    print("[InitDB] Database initialization complete!")

if __name__ == "__main__":
    init_database()

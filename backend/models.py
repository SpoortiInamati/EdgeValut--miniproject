from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Text, ForeignKey
from sqlalchemy.orm import relationship
from backend.database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    full_name = Column(String(100), nullable=False)
    employee_id = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(120), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False, default="Factory Operator")
    department = Column(String(100), default="Plant Floor")
    status = Column(String(20), default="Active")
    last_login = Column(String(50), default="Just now")
    created_at = Column(DateTime, default=datetime.utcnow)

    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")


class Machine(Base):
    __tablename__ = "machines"

    id = Column(String(50), primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    type = Column(String(50), nullable=False)
    line = Column(String(50), nullable=False)
    status = Column(String(30), default="Healthy")
    active = Column(Integer, default=1, nullable=False, index=True)
    anomaly_score = Column(Float, default=0.10)
    priority = Column(Float, default=1.0)
    operational_hours = Column(Float, default=1000.0)
    storage = Column(String(30), default="Both")
    issue_detected = Column(Text, default="Nominal telemetry.")
    recommendation = Column(Text, default="Standard operation cycle.")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    readings = relationship("MachineReading", back_populates="machine", cascade="all, delete-orphan")
    predictions = relationship("MachinePrediction", back_populates="machine", cascade="all, delete-orphan")
    tasks = relationship("MaintenanceRecord", back_populates="machine", cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="machine", cascade="all, delete-orphan")
    manual_reports = relationship("ManualIssueReport", back_populates="machine", cascade="all, delete-orphan")


class MachineReading(Base):
    __tablename__ = "machine_readings"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    machine_id = Column(String(50), ForeignKey("machines.id"), nullable=False, index=True)
    temperature = Column(Float, nullable=False)
    vibration = Column(Float, nullable=False)
    pressure = Column(Float, nullable=False)
    flow_rate = Column(Float, nullable=False)
    rpm = Column(Float, nullable=False)
    operational_hours = Column(Float, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)

    machine = relationship("Machine", back_populates="readings")


class MachinePrediction(Base):
    __tablename__ = "machine_predictions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    machine_id = Column(String(50), ForeignKey("machines.id"), nullable=False, index=True)
    reading_id = Column(Integer, ForeignKey("machine_readings.id"), nullable=True)
    rf_risk = Column(Float, nullable=False)
    if_anomaly = Column(Float, nullable=False)
    hybrid_risk = Column(Float, nullable=False)
    priority = Column(Float, nullable=False)
    predicted_status = Column(String(30), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)

    machine = relationship("Machine", back_populates="predictions")


class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"

    id = Column(String(50), primary_key=True, index=True)
    machine_id = Column(String(50), ForeignKey("machines.id"), nullable=False, index=True)
    title = Column(String(150), nullable=False)
    priority = Column(String(20), default="High")
    status = Column(String(20), default="Active")
    assigned_to = Column(String(100), default="Unassigned")
    due_date = Column(String(50), default="Due today")
    progress = Column(Integer, default=0)
    line = Column(String(50), default="Line A")
    est_downtime = Column(String(50), default="30 mins")
    parts = Column(String(200), default="Standard consumables")
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    machine = relationship("Machine", back_populates="tasks")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(String(50), primary_key=True, index=True)
    machine_id = Column(String(50), ForeignKey("machines.id"), nullable=False, index=True)
    severity = Column(String(20), nullable=False)  # Critical, High, Medium, Low
    source = Column(String(100), nullable=False)   # "AI Model" vs "Manually Reported - Not Detected by Model"
    description = Column(String(255), nullable=False)
    timestamp = Column(String(50), default="Just now")
    status = Column(String(20), default="New")     # New, Acknowledged, In Review, Resolved
    assigned_to = Column(String(100), default="Unassigned")
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)

    machine = relationship("Machine", back_populates="alerts")


class ManualIssueReport(Base):
    __tablename__ = "manual_issue_reports"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    machine_id = Column(String(50), ForeignKey("machines.id"), nullable=False, index=True)
    issue_category = Column(String(100), nullable=False)
    symptoms = Column(String(255), nullable=True)
    severity = Column(String(20), nullable=False)
    description = Column(Text, nullable=False)
    reporter_id = Column(String(50), nullable=False)
    reporter_name = Column(String(100), nullable=False)
    status = Column(String(30), default="Under Investigation")  # New, Confirmed, Under Investigation, Rejected, Resolved
    resolution_notes = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)

    machine = relationship("Machine", back_populates="manual_reports")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    title = Column(String(100), nullable=False)
    message = Column(String(255), nullable=False)
    severity = Column(String(20), default="Medium")
    read_status = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="notifications")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, nullable=True)
    user_name = Column(String(100), default="System")
    action = Column(String(50), nullable=False)
    target_type = Column(String(50), nullable=True)
    target_id = Column(String(50), nullable=True)
    details = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class DatasetRecord(Base):
    """Stores the full 20,000 industrial pump records from Large_Industrial_Pump_Maintenance_Dataset.csv"""
    __tablename__ = "dataset_records"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    pump_id = Column(Integer, nullable=False, index=True)
    temperature = Column(Float, nullable=False)
    vibration = Column(Float, nullable=False)
    pressure = Column(Float, nullable=False)
    flow_rate = Column(Float, nullable=False)
    rpm = Column(Float, nullable=False)
    operational_hours = Column(Float, nullable=False)
    maintenance_flag = Column(Integer, nullable=False, index=True)


class WalLogEntry(Base):
    """Persistent WAL audit log stored in SQLite (E2 Durability)"""
    __tablename__ = "wal_log"

    lsn = Column(Integer, primary_key=True, index=True)
    crc32 = Column(String(16), nullable=False)
    entry_type = Column(String(32), nullable=False)
    record_id = Column(String(100), nullable=False, index=True)
    payload = Column(Text, nullable=False)
    applied_ts = Column(Integer, nullable=False)


class SystemMeta(Base):
    """Stores checkpoint_lsn, checkpoint_ts and engine metadata in SQLite"""
    __tablename__ = "meta"

    key = Column(String(64), primary_key=True)
    value = Column(Text, nullable=False)


class SystemEvent(Base):
    """Persisted engine lifecycle & persistence event log"""
    __tablename__ = "system_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts = Column(Integer, nullable=False, index=True)
    type = Column(String(64), nullable=False)
    detail = Column(Text, nullable=True)

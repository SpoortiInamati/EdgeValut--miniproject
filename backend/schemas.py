from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Optional, List, Dict, Any
from datetime import datetime

# --- Auth & User Schemas ---
class UserBase(BaseModel):
    full_name: str
    email: EmailStr
    employee_id: Optional[str] = None
    role: str
    department: Optional[str] = "Plant Floor"

class UserCreate(UserBase):
    password: str

class UserLogin(BaseModel):
    email: str
    password: str
    role_session: Optional[str] = None

class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    role: Optional[str] = None
    department: Optional[str] = None
    status: Optional[str] = None

class PasswordChange(BaseModel):
    old_password: str
    new_password: str

class UserResponse(UserBase):
    id: int
    status: str
    last_login: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

# --- Machine & Sensor Reading Schemas ---
class ReadingCreate(BaseModel):
    machine_id: Optional[str] = None
    temperature: Optional[float] = None
    vibration: Optional[float] = None
    pressure: Optional[float] = None
    flow_rate: Optional[float] = None
    rpm: Optional[float] = None
    operational_hours: Optional[float] = None

class ReadingResponse(ReadingCreate):
    id: int
    timestamp: datetime
    machine_status: Optional[str] = None
    predicted_status: Optional[str] = None
    hybrid_risk_score: Optional[float] = None
    priority: Optional[float] = None
    rf_risk_probability: Optional[float] = None
    if_anomaly_score: Optional[float] = None
    recommendation: Optional[str] = None
    issue_detected: Optional[str] = None
    alert_required: Optional[bool] = None
    alert_created: Optional[bool] = None
    alert_id: Optional[str] = None
    alert_severity: Optional[str] = None
    fallback_used: Optional[bool] = False
    fallback_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class MachineCreate(BaseModel):
    id: str
    name: str
    type: str
    line: str
    temperature: float
    vibration: float
    pressure: float
    flow_rate: float
    rpm: float
    operational_hours: float

class MachineUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    line: Optional[str] = None
    status: Optional[str] = None
    recommendation: Optional[str] = None

class MachineResponse(BaseModel):
    id: str
    name: str
    type: str
    line: str
    status: str
    temp: float
    vibration: float
    pressure: float
    rpm: float
    flow_rate: float
    hours: float
    anomaly_score: float = 0.1
    priority: float = 1.0
    storage: str = "Both"
    cache_score: Optional[float] = 0.0
    frequency: Optional[int] = 0
    recency_mins: Optional[int] = 0
    ttl_mins: Optional[int] = 60
    issue_detected: Optional[str] = None
    recommendation: Optional[str] = None

class MachineDetailResponse(BaseModel):
    machine: MachineResponse
    recent_readings: List[ReadingResponse]
    storage_telemetry: Dict[str, Any]
    anomaly_diagnosis: Dict[str, Any]

# --- ML Schemas ---
class MLPredictionRequest(BaseModel):
    temperature: Optional[float] = None
    vibration: Optional[float] = None
    pressure: Optional[float] = None
    flow_rate: Optional[float] = None
    rpm: Optional[float] = None
    operational_hours: Optional[float] = None

class MLPredictionResponse(BaseModel):
    rf_risk_probability: float
    if_anomaly_score: float
    hybrid_risk_score: float
    priority: float
    predicted_status: str
    recommendation: str
    issue_detected: Optional[str] = "None"
    alert_required: Optional[bool] = False
    alert_severity: Optional[str] = "None"
    fallback_used: Optional[bool] = False
    fallback_reason: Optional[str] = None

class MLMetricsResponse(BaseModel):
    total_records: int
    train_records: int
    test_records: int
    features: List[str]
    target: str
    accuracy: float
    precision: float
    recall: float
    f1_score: float
    confusion_matrix: Dict[str, int]
    feature_importance: List[Dict[str, Any]]

# --- Alerts & Manual Reports ---
class AlertCreate(BaseModel):
    machine_id: str
    severity: str
    source: str
    description: str
    assigned_to: Optional[str] = "Unassigned"
    notes: Optional[str] = None

class AlertResponse(BaseModel):
    id: str
    machine_id: str
    machine_name: str
    severity: str
    source: str
    description: str
    timestamp: str
    status: str
    assigned_to: str
    notes: Optional[str] = None

class ManualIssueCreate(BaseModel):
    machine_id: str
    issue_category: str
    symptoms: Optional[str] = ""
    severity: str
    description: str

class ManualIssueResponse(BaseModel):
    id: int
    machine_id: str
    issue_category: str
    symptoms: Optional[str]
    severity: str
    description: str
    reporter_id: str
    reporter_name: str
    status: str
    resolution_notes: Optional[str]
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Maintenance Task Schemas ---
class TaskCreate(BaseModel):
    machine_id: str
    title: str
    priority: str
    assigned_to: Optional[str] = "Unassigned"
    due_date: Optional[str] = "Due today"
    est_downtime: Optional[str] = "30 mins"
    parts: Optional[str] = "Standard consumables"
    line: Optional[str] = "Line A • Packaging"

class TaskUpdateProgress(BaseModel):
    progress: int = Field(..., ge=0, le=100)
    status: Optional[str] = None
    notes: Optional[str] = None

class TaskResponse(BaseModel):
    id: str
    machine_id: str
    machine_name: str
    title: str
    priority: str
    status: str
    assigned_to: str
    due_date: str
    progress: int
    line: str
    est_downtime: str
    parts: str

# --- Storage & Cache Schemas ---
class HybridScoreCalcRequest(BaseModel):
    priority: float = Field(..., ge=0, le=10)
    frequency: int = Field(..., ge=0)
    recency: float = Field(..., ge=0, le=10)
    ttl: float = Field(..., ge=0, le=10)

class HybridScoreCalcResponse(BaseModel):
    score: float
    formula: str
    breakdown: Dict[str, float]

class CacheStatsResponse(BaseModel):
    capacity_mb: int
    occupancy_mb: int
    occupancy_pct: float
    cached_records_count: int
    persistent_records_count: int
    hit_count: int
    miss_count: int
    hit_rate: float
    miss_rate: float
    avg_cache_latency_ms: float
    avg_persistent_latency_ms: float
    eviction_count: int
    wal_segments: int
    wal_status: str

# --- Analytics Schemas ---
class AnalyticsSummaryResponse(BaseModel):
    total_machines: int
    healthy_count: int
    abnormal_count: int
    maintenance_count: int
    offline_count: int
    healthy_percentage: float
    unresolved_alerts_count: int
    critical_alerts_count: int
    active_tasks_count: int
    completed_tasks_count: int
    mtbf_hours: float
    downtime_saved_hours: float
    financial_savings_usd: float
    production_readiness: Dict[str, int]

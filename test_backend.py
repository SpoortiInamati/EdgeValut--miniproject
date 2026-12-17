#!/usr/bin/env python3
"""
EdgeVault Comprehensive Backend & Integration Test Suite
Verifies all 17 critical modules specified in STEP 15.
"""

import sys
import json
from fastapi.testclient import TestClient
from backend.main import app
from backend.database import SessionLocal
from backend.models import Machine, User, Alert, MaintenanceRecord, DatasetRecord, AuditLog

client = TestClient(app)

def test_suite():
    passed = 0
    total = 0

    def assert_test(name, condition, details=""):
        nonlocal passed, total
        total += 1
        if condition:
            passed += 1
            print(f"  [PASS] Test {total}: {name}")
        else:
            print(f"  [FAIL] Test {total}: {name} -> {details}")

    print("\n" + "=" * 65)
    print("=== Running EdgeVault Full-Stack Test Suite ===")
    print("=" * 65)

    # 1. Health check
    res = client.get("/health")
    assert_test("Backend Health Check", res.status_code == 200 and res.json()["status"] == "HEALTHY", res.text)

    # 2. Auth: Register & Login Test Operator
    client.post("/api/auth/register", json={
        "full_name": "Test Operator",
        "employee_id": "TEST-OP-1",
        "email": "test.op@edgevault.io",
        "role": "Factory Operator",
        "password": "password123"
    })
    res = client.post("/api/auth/login", json={"email": "test.op@edgevault.io", "password": "password123"})
    assert_test("Auth Login (Factory Operator)", res.status_code == 200 and "access_token" in res.json(), res.text)
    operator_token = res.json().get("access_token")

    # 3. Auth: Register & Login Test Admin
    client.post("/api/auth/register", json={
        "full_name": "Test Administrator",
        "employee_id": "TEST-ADM-1",
        "email": "test.admin@edgevault.io",
        "role": "System Administrator",
        "password": "password123"
    })
    res = client.post("/api/auth/login", json={"email": "test.admin@edgevault.io", "password": "password123"})
    assert_test("Auth Login (System Administrator)", res.status_code == 200 and res.json()["user"]["role"] == "System Administrator", res.text)
    admin_token = res.json().get("access_token")

    # 4. Get Current User with Token
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.get("/api/auth/me", headers=headers)
    assert_test("Current User Profile (RBAC)", res.status_code == 200 and res.json()["email"] == "test.admin@edgevault.io", res.text)

    # 5. Get Machines Fleet
    res = client.get("/api/machines")
    assert_test("Get Machines Fleet", res.status_code == 200 and len(res.json()) >= 48, f"Count: {len(res.json()) if res.status_code == 200 else 'Error'}")

    # 6. Machine Creation with Live ML Evaluation
    import time
    test_m_id = f"TEST-PMP-{int(time.time() * 1000) % 100000}"
    new_m = {
        "id": test_m_id,
        "name": "Centrifugal Test Pump",
        "type": "Centrifugal Pump",
        "line": "Line A • Packaging",
        "temperature": 78.5,
        "vibration": 3.8,
        "pressure": 180.0,
        "flow_rate": 12.0,
        "rpm": 1750,
        "operational_hours": 3200
    }
    res = client.post("/api/machines", json=new_m, headers=headers)
    assert_test("Register Machine with Live ML Prediction", res.status_code == 200 and res.json()["id"] == test_m_id, res.text)

    # 7. Machine Detail with Hybrid Cache vs SQLite Verification
    res = client.get(f"/api/machines/{test_m_id}")
    assert_test("Machine Detail & Storage Telemetry", res.status_code == 200 and "storage_telemetry" in res.json() and "retrieval_latency_ms" in res.json()["storage_telemetry"], res.text)

    # 8. Adding Sensor Reading without Overwriting History
    reading_payload = {
        "machine_id": test_m_id,
        "temperature": 82.0,
        "vibration": 4.6,  # elevated vibration
        "pressure": 185.0,
        "flow_rate": 11.5,
        "rpm": 1740,
        "operational_hours": 3201
    }
    res = client.post(f"/api/machines/{test_m_id}/readings", json=reading_payload)
    assert_test("Add Sensor Reading without Overwriting History", res.status_code == 200 and res.json()["temperature"] == 82.0, res.text)

    # 9. Time-Series Reading History for Charts
    res = client.get(f"/api/machines/{test_m_id}/history")
    assert_test("Machine Telemetry History for Charts", res.status_code == 200 and len(res.json()["timestamps"]) >= 2, res.text)

    # 10. ML Prediction Endpoint H(x) = 0.6 R(x) + 0.4 A(x)
    ml_input = {
        "temperature": 85.0,
        "vibration": 5.2,
        "pressure": 240.0,
        "flow_rate": 15.0,
        "rpm": 2900,
        "operational_hours": 7500
    }
    res = client.post("/api/ml/predict", json=ml_input)
    assert_test("ML Hybrid Risk Prediction (0.6R + 0.4A)", res.status_code == 200 and "hybrid_risk_score" in res.json() and "rf_risk_probability" in res.json(), res.text)

    # 11. ML Evaluation Metrics
    res = client.get("/api/ml/metrics")
    assert_test("ML Metrics on 20,000 Dataset", res.status_code == 200 and res.json()["total_records"] == 20000 and "confusion_matrix" in res.json(), res.text)

    # 12. Query 20,000 Dataset from SQLite
    res = client.get("/api/ml/dataset?flag=1&page=1&page_size=10")
    assert_test("Query 20,000 Records from SQLite", res.status_code == 200 and len(res.json()["records"]) == 10 and res.json()["total"] > 4000, res.text)

    # 13. Manual Issue Reporting (Tagged "Manually Reported - Not Detected by Model")
    manual_issue = {
        "machine_id": test_m_id,
        "issue_category": "Acoustic / High-Pitch Noise",
        "symptoms": "Intermittent high-pitch harmonics on Line A",
        "severity": "Medium",
        "description": "Floor operator heard audible noise during shift rotation"
    }
    res = client.post("/api/alerts/manual-report", json=manual_issue, headers={"Authorization": f"Bearer {operator_token}"})
    assert_test("Manual Issue Reporting with Label", res.status_code == 200 and res.json()["reporter_name"] != "", res.text)

    # Check alert queue for source tag
    res = client.get("/api/alerts")
    manual_found = any("Manually Reported - Not Detected by Model" in a["source"] for a in res.json())
    assert_test("Alert Queue Tagged 'Manually Reported - Not Detected by Model'", manual_found, "Tag not found in alert source")

    # 14. Acknowledge and Resolve Alert
    first_alert = res.json()[0]
    res_ack = client.put(f"/api/alerts/{first_alert['id']}/acknowledge")
    res_res = client.put(f"/api/alerts/{first_alert['id']}/resolve?notes=Inspected%20and%20lubricated")
    assert_test("Alert Triage (Acknowledge & Resolve)", res_ack.status_code == 200 and res_res.status_code == 200 and res_res.json()["status"] == "Resolved", f"Ack: {res_ack.status_code}, Res: {res_res.status_code}")

    # 15. Maintenance Task Lifecycle
    task_payload = {
        "machine_id": test_m_id,
        "title": "Drive-end bearing replacement",
        "priority": "Critical",
        "assigned_to": "Morgan Lee",
        "due_date": "Due today, 17:00",
        "est_downtime": "45 mins",
        "parts": "SKF 6312-2Z",
        "line": "Line A • Packaging"
    }
    res_task = client.post("/api/maintenance/tasks", json=task_payload)
    created_task_id = res_task.json().get("id")
    res_comp = client.put(f"/api/maintenance/tasks/{created_task_id}/complete")
    assert_test("Maintenance Work Order (Create & 100% Complete)", res_task.status_code == 200 and res_comp.status_code == 200 and res_comp.json()["status"] == "Completed", f"Task: {res_task.text}, Comp: {res_comp.text}")

    # 16. Hybrid Cache Telemetry, Algorithm 6 Score Calc, Algorithm 7 Eviction, Algorithm 10 WAL Recovery
    res_stats = client.get("/api/storage/cache/stats")
    res_calc = client.post("/api/storage/cache/calculate-score", json={"priority": 9.2, "frequency": 50, "recency": 8.0, "ttl": 9.0})
    res_evict = client.post("/api/storage/cache/evict")
    res_wal = client.post("/api/storage/cache/simulate-wal-recovery")
    assert_test("Hybrid Cache Engine (Algorithms 6, 7, 10)", (
        res_stats.status_code == 200 and
        res_calc.status_code == 200 and res_calc.json()["score"] == 22.1 and
        res_evict.status_code == 200 and
        res_wal.status_code == 200 and res_wal.json()["status"] == "SUCCESS"
    ), f"Stats: {res_stats.status_code}, Calc: {res_calc.json()}, Evict: {res_evict.json()}, WAL: {res_wal.json()}")

    # 17. Analytics Dashboard Calculations
    res_analytics = client.get("/api/analytics/dashboard")
    assert_test("Analytics Dashboard Calculations from SQLite", res_analytics.status_code == 200 and res_analytics.json()["total_machines"] >= 48 and "production_readiness" in res_analytics.json(), res_analytics.text)

    # 18. User Management (List & Toggle Status)
    res_users = client.get("/api/users")
    assert_test("User Management (RBAC API Query)", res_users.status_code == 200 and isinstance(res_users.json(), list), res_users.text)

    # Clean up test machine and test users
    client.delete(f"/api/machines/{test_m_id}", headers=headers)
    db = SessionLocal()
    db.query(User).filter(User.email.in_(["test.op@edgevault.io", "test.admin@edgevault.io"])).delete()
    db.query(AuditLog).filter(AuditLog.target_type == "User").delete()
    db.commit()
    db.close()

    print("=" * 65)
    print(f"=== Test Results: {passed}/{total} Passed ===")
    print("=" * 65 + "\n")
    return passed == total

if __name__ == "__main__":
    success = test_suite()
    sys.exit(0 if success else 1)

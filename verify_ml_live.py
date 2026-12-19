"""Smoke test for live ML prediction and alert ingestion endpoints."""

import json
import os
import urllib.request

BASE_URL = os.getenv("EDGEVAULT_BASE_URL", "http://127.0.0.1:5000").rstrip("/")


def check_prediction(payload: dict, label: str) -> None:
    req = urllib.request.Request(
        f"{BASE_URL}/api/ml/predict",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        print(f"[{label}]")
        print(f"  status: {data['predicted_status']}")
        print(
            f"  hybrid: {data['hybrid_risk_score']} "
            f"(rf={data['rf_risk_probability']}, if={data['if_anomaly_score']})"
        )
        print(f"  priority: {data['priority']}")
        print(f"  alert: {data['alert_required']} ({data['alert_severity']})")
        print(f"  issue: {data['issue_detected']}")
        print(f"  recommendation: {data['recommendation']}\n")


def check_ingest_alert() -> None:
    with urllib.request.urlopen(f"{BASE_URL}/api/machines") as resp:
        machines = json.loads(resp.read().decode("utf-8"))
        first_m = machines[0]["id"]

    payload = {
        "temperature": 89.5,
        "vibration": 4.8,
        "pressure": 120.0,
        "flow_rate": 6.8,
        "rpm": 1780,
        "operational_hours": 9100,
    }
    req = urllib.request.Request(
        f"{BASE_URL}/api/machines/{first_m}/readings",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        reading_res = json.loads(resp.read().decode("utf-8"))
        print(f"[Ingestion: {first_m}]")
        print(f"  reading_id: {reading_res['id']}")
        print(f"  predicted_status: {reading_res['predicted_status']}")
        print(f"  hybrid_risk: {reading_res['hybrid_risk_score']}")
        print(f"  alert_required: {reading_res['alert_required']}\n")

    with urllib.request.urlopen(f"{BASE_URL}/api/alerts") as resp:
        alerts = json.loads(resp.read().decode("utf-8"))
        print(f"[Alerts: total={len(alerts)}]")
        if alerts:
            latest = alerts[0]
            print(f"  machine: {latest['machine_id']} severity={latest['severity']} status={latest['status']}")
            print(f"  description: {latest.get('description', latest.get('message'))}")


if __name__ == "__main__":
    check_prediction(
        {"temperature": 62.0, "vibration": 1.4, "pressure": 160.0, "flow_rate": 11.0, "rpm": 1500, "operational_hours": 1200},
        "Nominal pump",
    )
    check_prediction(
        {"temperature": 77.0, "vibration": 2.9, "pressure": 148.0, "flow_rate": 9.2, "rpm": 1550, "operational_hours": 6500},
        "Degrading pump",
    )
    check_prediction(
        {"temperature": 88.0, "vibration": 4.6, "pressure": 125.0, "flow_rate": 7.5, "rpm": 1750, "operational_hours": 8900},
        "High-risk bearing wear",
    )
    check_ingest_alert()

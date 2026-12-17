import urllib.request
import json

def test_ml(payload, label):
    req = urllib.request.Request(
        'http://localhost:5000/api/ml/predict',
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        print(f"=== {label} ===")
        print(f"  Status: {data['predicted_status']}")
        print(f"  Hybrid Score: {data['hybrid_risk_score']} (RF: {data['rf_risk_probability']}, IF: {data['if_anomaly_score']})")
        print(f"  Cache Priority: {data['priority']}")
        print(f"  Alert Required: {data['alert_required']} ({data['alert_severity']})")
        print(f"  Issue: {data['issue_detected']}")
        print(f"  Recommendation: {data['recommendation']}\n")

# Also test ingesting a live reading to a real machine to see if alert is inserted into alerts table
def test_ingest_alert():
    # 1. Fetch machines
    req = urllib.request.Request('http://localhost:5000/api/machines')
    with urllib.request.urlopen(req) as resp:
        machines = json.loads(resp.read().decode('utf-8'))
        first_m = machines[0]['id']

    # 2. Add an abnormal reading to this machine
    payload = {
        'temperature': 89.5,
        'vibration': 4.8,
        'pressure': 120.0,
        'flow_rate': 6.8,
        'rpm': 1780,
        'operational_hours': 9100
    }
    req = urllib.request.Request(
        f'http://localhost:5000/api/machines/{first_m}/readings',
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    with urllib.request.urlopen(req) as resp:
        reading_res = json.loads(resp.read().decode('utf-8'))
        print(f"=== Ingestion on Machine {first_m} ===")
        print(f"  Saved Reading ID: {reading_res['id']}")
        print(f"  Predicted Status: {reading_res['predicted_status']}")
        print(f"  Hybrid Risk: {reading_res['hybrid_risk_score']}")
        print(f"  Alert Required: {reading_res['alert_required']}\n")

    # 3. Check alerts table
    req = urllib.request.Request('http://localhost:5000/api/alerts')
    with urllib.request.urlopen(req) as resp:
        alerts = json.loads(resp.read().decode('utf-8'))
        print(f"=== Alerts Table (Total Alerts: {len(alerts)}) ===")
        latest = alerts[0] if alerts else None
        if latest:
            print(f"  Latest Alert Machine: {latest['machine_id']}")
            print(f"  Severity: {latest['severity']}")
            print(f"  Description: {latest.get('description', latest.get('message'))}")
            print(f"  Status: {latest['status']}")

if __name__ == '__main__':
    test_ml({'temperature': 62.0, 'vibration': 1.4, 'pressure': 160.0, 'flow_rate': 11.0, 'rpm': 1500, 'operational_hours': 1200}, 'Healthy Pump C (PPT Slide 16 Example)')
    test_ml({'temperature': 77.0, 'vibration': 2.9, 'pressure': 148.0, 'flow_rate': 9.2, 'rpm': 1550, 'operational_hours': 6500}, 'Warning Pump B (PPT Slide 16 Example)')
    test_ml({'temperature': 88.0, 'vibration': 4.6, 'pressure': 125.0, 'flow_rate': 7.5, 'rpm': 1750, 'operational_hours': 8900}, 'Critical Bearing Failure Pump A (PPT Slide 16 Example)')
    test_ingest_alert()

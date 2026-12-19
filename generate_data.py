import json
import random

random.seed(42)

machines = [
    {
        'id': 'CMP-220',
        'name': 'Air Compressor B2',
        'type': 'Compressor',
        'line': 'Line B • Mixing',
        'temp': 82.7,
        'vibration': 5.8,
        'pressure': 245.5,
        'rpm': 2980,
        'flow_rate': 14.2,
        'hours': 7850,
        'status': 'Abnormal',
        'anomaly_score': 0.92,
        'priority': 9.2,
        'storage': 'Hybrid Cache',
        'cache_score': 24.8,
        'frequency': 94,
        'recency_mins': 2,
        'ttl_mins': 45,
        'issue_detected': 'Drive-end bearing high vibration exceeding safe limits',
        'recommendation': 'Replace drive-end bearing and balance impeller within 12 hours.'
    },
    {
        'id': 'PMP-104',
        'name': 'Coolant Pump A1',
        'type': 'Centrifugal Pump',
        'line': 'Line A • Packaging',
        'temp': 68.4,
        'vibration': 2.1,
        'pressure': 142.0,
        'rpm': 1450,
        'flow_rate': 9.8,
        'hours': 3420,
        'status': 'Healthy',
        'anomaly_score': 0.12,
        'priority': 1.2,
        'storage': 'Both',
        'cache_score': 16.2,
        'frequency': 42,
        'recency_mins': 5,
        'ttl_mins': 120,
        'issue_detected': 'None. Baseline nominal.',
        'recommendation': 'Continue regular inspection interval.'
    },
    {
        'id': 'MTR-317',
        'name': 'Conveyor Motor A4',
        'type': 'Motor',
        'line': 'Line A • Packaging',
        'temp': 72.1,
        'vibration': 2.9,
        'pressure': 180.2,
        'rpm': 1720,
        'flow_rate': 11.0,
        'hours': 4120,
        'status': 'Healthy',
        'anomaly_score': 0.28,
        'priority': 2.8,
        'storage': 'SQLite Persistent',
        'cache_score': 9.4,
        'frequency': 18,
        'recency_mins': 18,
        'ttl_mins': 15,
        'issue_detected': 'Mild temperature variation, within tolerance.',
        'recommendation': 'Scheduled lubrication route on Friday service window.'
    },
    {
        'id': 'PMP-102',
        'name': 'Feed Pump B1',
        'type': 'Centrifugal Pump',
        'line': 'Line B • Mixing',
        'temp': 89.4,
        'vibration': 4.6,
        'pressure': 265.0,
        'rpm': 2650,
        'flow_rate': 15.8,
        'hours': 6940,
        'status': 'Maintenance Required',
        'anomaly_score': 0.76,
        'priority': 7.6,
        'storage': 'Both',
        'cache_score': 21.5,
        'frequency': 78,
        'recency_mins': 3,
        'ttl_mins': 60,
        'issue_detected': 'Mechanical seal leakage risk and elevated pressure gradient',
        'recommendation': 'Inspect mechanical seal and gland packing within 8 hours.'
    },
    {
        'id': 'FAN-019',
        'name': 'Cooling Exhaust C1',
        'type': 'Fan',
        'line': 'Line C • Utilities',
        'temp': 58.2,
        'vibration': 3.8,
        'pressure': 115.0,
        'rpm': 1980,
        'flow_rate': 18.5,
        'hours': 5230,
        'status': 'Abnormal',
        'anomaly_score': 0.48,
        'priority': 4.8,
        'storage': 'Hybrid Cache',
        'cache_score': 15.3,
        'frequency': 56,
        'recency_mins': 7,
        'ttl_mins': 90,
        'issue_detected': 'Aerodynamic buffeting and vane imbalance',
        'recommendation': 'Clean intake filter screen and inspect vane angle.'
    },
    {
        'id': 'PMP-101',
        'name': 'Booster Pump A2',
        'type': 'Centrifugal Pump',
        'line': 'Line A • Packaging',
        'temp': 65.0,
        'vibration': 1.8,
        'pressure': 155.0,
        'rpm': 1500,
        'flow_rate': 10.5,
        'hours': 2150,
        'status': 'Healthy',
        'anomaly_score': 0.15,
        'priority': 1.5,
        'storage': 'Both',
        'cache_score': 14.2,
        'frequency': 35,
        'recency_mins': 12,
        'ttl_mins': 180,
        'issue_detected': 'None. Operating smoothly.',
        'recommendation': 'Normal operation.'
    },
    {
        'id': 'PRS-505',
        'name': 'Hydraulic Press C2',
        'type': 'Press',
        'line': 'Line C • Utilities',
        'temp': 94.2,
        'vibration': 4.9,
        'pressure': 288.0,
        'rpm': 1120,
        'flow_rate': 6.2,
        'hours': 8400,
        'status': 'Maintenance Required',
        'anomaly_score': 0.89,
        'priority': 8.9,
        'storage': 'Both',
        'cache_score': 23.4,
        'frequency': 85,
        'recency_mins': 1,
        'ttl_mins': 30,
        'issue_detected': 'Hydraulic cylinder bypass and excessive fluid heating',
        'recommendation': 'Rebuild high-pressure seals and replace hydraulic fluid.'
    },
    {
        'id': 'GEN-042',
        'name': 'Auxiliary Generator C3',
        'type': 'Generator',
        'line': 'Line C • Utilities',
        'temp': 24.0,
        'vibration': 0.0,
        'pressure': 0.0,
        'rpm': 0,
        'flow_rate': 0.0,
        'hours': 9210,
        'status': 'Offline',
        'anomaly_score': 0.0,
        'priority': 0.0,
        'storage': 'SQLite Persistent',
        'cache_score': 0.2,
        'frequency': 2,
        'recency_mins': 340,
        'ttl_mins': 0,
        'issue_detected': 'Offline. Inspect physical network and power bus connection.',
        'recommendation': 'Perform bus telemetry ping and restart telemetry gateway.'
    },
    {
        'id': 'PMP-105',
        'name': 'Slurry Pump B3',
        'type': 'Centrifugal Pump',
        'line': 'Line B • Mixing',
        'temp': 79.5,
        'vibration': 3.2,
        'pressure': 210.0,
        'rpm': 1890,
        'flow_rate': 12.4,
        'hours': 4800,
        'status': 'Abnormal',
        'anomaly_score': 0.42,
        'priority': 4.2,
        'storage': 'Hybrid Cache',
        'cache_score': 14.8,
        'frequency': 49,
        'recency_mins': 6,
        'ttl_mins': 75,
        'issue_detected': 'Abrasive particle drag in housing casing',
        'recommendation': 'Inspect wear rings on next scheduled shift change.'
    },
    {
        'id': 'CMP-221',
        'name': 'Nitrogen Compressor C4',
        'type': 'Compressor',
        'line': 'Line C • Utilities',
        'temp': 71.0,
        'vibration': 2.4,
        'pressure': 195.0,
        'rpm': 2400,
        'flow_rate': 8.9,
        'hours': 3100,
        'status': 'Healthy',
        'anomaly_score': 0.22,
        'priority': 2.2,
        'storage': 'Both',
        'cache_score': 13.9,
        'frequency': 38,
        'recency_mins': 11,
        'ttl_mins': 160,
        'issue_detected': 'None. Pressure delivery stable.',
        'recommendation': 'Routine inspection.'
    },
    {
        'id': 'MTR-318',
        'name': 'Mixer Drive Motor B4',
        'type': 'Motor',
        'line': 'Line B • Mixing',
        'temp': 69.2,
        'vibration': 2.3,
        'pressure': 160.0,
        'rpm': 1650,
        'flow_rate': 10.1,
        'hours': 3890,
        'status': 'Healthy',
        'anomaly_score': 0.19,
        'priority': 1.9,
        'storage': 'Both',
        'cache_score': 12.5,
        'frequency': 31,
        'recency_mins': 14,
        'ttl_mins': 200,
        'issue_detected': 'None. Load current balanced.',
        'recommendation': 'Nominal operation.'
    },
    {
        'id': 'VAL-108',
        'name': 'Feed Regulating Valve B5',
        'type': 'Valve',
        'line': 'Line B • Mixing',
        'temp': 22.0,
        'vibration': 0.0,
        'pressure': 0.0,
        'rpm': 0,
        'flow_rate': 0.0,
        'hours': 7300,
        'status': 'Offline',
        'anomaly_score': 0.0,
        'priority': 0.0,
        'storage': 'SQLite Persistent',
        'cache_score': 0.2,
        'frequency': 1,
        'recency_mins': 520,
        'ttl_mins': 0,
        'issue_detected': 'Modbus RTU bus link timeout. Transmitter silent.',
        'recommendation': 'Check RS-485 termination resistor and 24V DC auxiliary PSU.'
    },
    {
        'id': 'PMP-103',
        'name': 'Transfer Pump A3',
        'type': 'Centrifugal Pump',
        'line': 'Line A • Packaging',
        'temp': 88.0,
        'vibration': 4.1,
        'pressure': 235.0,
        'rpm': 2550,
        'flow_rate': 14.5,
        'hours': 6100,
        'status': 'Maintenance Required',
        'anomaly_score': 0.68,
        'priority': 6.8,
        'storage': 'Hybrid Cache',
        'cache_score': 19.8,
        'frequency': 65,
        'recency_mins': 4,
        'ttl_mins': 40,
        'issue_detected': 'Impeller cavitation and micro-pitting symptoms',
        'recommendation': 'Adjust suction head NPSH margin and schedule impeller service.'
    },
    {
        'id': 'FAN-020',
        'name': 'Blower Fan A5',
        'type': 'Fan',
        'line': 'Line A • Packaging',
        'temp': 78.0,
        'vibration': 3.5,
        'pressure': 130.0,
        'rpm': 2100,
        'flow_rate': 16.0,
        'hours': 5100,
        'status': 'Abnormal',
        'anomaly_score': 0.44,
        'priority': 4.4,
        'storage': 'Hybrid Cache',
        'cache_score': 15.6,
        'frequency': 52,
        'recency_mins': 8,
        'ttl_mins': 85,
        'issue_detected': 'Belt tension loose, minor frequency harmonics',
        'recommendation': 'Re-tension drive belt and check pulley alignment.'
    }
]

# Total target: 48 machines
# Healthy: 39, Abnormal: 4, Maintenance Required: 3, Offline: 2
# Currently we have:
# Healthy: 5 (PMP-104, MTR-317, PMP-101, CMP-221, MTR-318)
# Abnormal: 4 (CMP-220, FAN-019, PMP-105, FAN-020)
# Maintenance Required: 3 (PMP-102, PRS-505, PMP-103)
# Offline: 2 (GEN-042, VAL-108)
# We need exactly 34 more Healthy machines to reach 39 healthy + 4 abnormal + 3 maint + 2 offline = 48 total!

lines = ['Line A • Packaging', 'Line B • Mixing', 'Line C • Utilities', 'Line D • Finishing']
types = ['Centrifugal Pump', 'Motor', 'Compressor', 'Fan', 'Hydraulic Press']

current_idx = 106
while len(machines) < 48:
    m_type = random.choice(types)
    prefix = 'PMP' if 'Pump' in m_type else ('MTR' if 'Motor' in m_type else ('CMP' if 'Compressor' in m_type else ('FAN' if 'Fan' in m_type else 'PRS')))
    m_id = f'{prefix}-{current_idx}'
    current_idx += 1
    m_line = random.choice(lines)
    temp = round(random.uniform(55.0, 74.0), 1)
    vib = round(random.uniform(1.2, 2.6), 1)
    pres = round(random.uniform(130.0, 190.0), 1)
    rpm = random.choice([1200, 1440, 1500, 1750, 2200])
    flow = round(random.uniform(8.0, 15.0), 1)
    hours = random.randint(1200, 5000)
    score = round(random.uniform(0.08, 0.28), 2)
    priority = round(score * 10, 1)
    freq = random.randint(15, 45)
    recency = random.randint(5, 30)
    ttl = random.randint(60, 240)
    cache_score = round(0.5 * priority + 0.3 * freq + 0.2 * recency + 0.1 * (ttl // 10), 1)
    
    machines.append({
        'id': m_id,
        'name': f'{m_type} {m_id}',
        'type': m_type,
        'line': m_line,
        'temp': temp,
        'vibration': vib,
        'pressure': pres,
        'rpm': rpm,
        'flow_rate': flow,
        'hours': hours,
        'status': 'Healthy',
        'anomaly_score': score,
        'priority': priority,
        'storage': random.choice(['Both', 'Hybrid Cache', 'SQLite Persistent']),
        'cache_score': cache_score,
        'frequency': freq,
        'recency_mins': recency,
        'ttl_mins': ttl,
        'issue_detected': 'Nominal telemetry. No anomalies detected.',
        'recommendation': 'Standard operation and regular inspection cycle.'
    })

# Alerts matching screenshots and manual reports
alerts = [
    {
        'id': 'ALT-9041',
        'machine_id': 'CMP-220',
        'machine_name': 'Air Compressor B2',
        'severity': 'Critical',
        'source': 'AI Model',
        'description': 'Vibration threshold exceeded (5.8 mm/s vs 3.5 mm/s limit)',
        'timestamp': '4 min ago',
        'status': 'New',
        'assigned_to': 'Morgan Lee',
        'notes': 'High harmonic detected on bearing sensor 2. Escalated to shift maintenance.'
    },
    {
        'id': 'ALT-9038',
        'machine_id': 'PMP-102',
        'machine_name': 'Feed Pump B1',
        'severity': 'High',
        'source': 'AI Model',
        'description': 'Service window due: Mechanical seal inspection within 8 hours',
        'timestamp': '38 min ago',
        'status': 'Acknowledged',
        'assigned_to': 'Avery Morgan',
        'notes': 'Scheduled for shift transition at 14:00.'
    },
    {
        'id': 'ALT-9022',
        'machine_id': 'PRS-505',
        'machine_name': 'Hydraulic Press C2',
        'severity': 'Critical',
        'source': 'AI Model',
        'description': 'Hydraulic pressure drop & thermal runaway detected (94.2 °C)',
        'timestamp': '1 hour ago',
        'status': 'In Review',
        'assigned_to': 'Morgan Lee',
        'notes': 'Fluid level sensor checked. Pressure relief valve sticking suspected.'
    },
    {
        'id': 'ALT-9015',
        'machine_id': 'FAN-019',
        'machine_name': 'Cooling Exhaust C1',
        'severity': 'Medium',
        'source': 'AI Model',
        'description': 'Vane imbalance causing low aerodynamic throughput',
        'timestamp': '2 hours ago',
        'status': 'Acknowledged',
        'assigned_to': 'David Vance',
        'notes': 'Filter cleaning scheduled.'
    },
    {
        'id': 'ALT-8992',
        'machine_id': 'MTR-317',
        'machine_name': 'Conveyor Motor A4',
        'severity': 'Medium',
        'source': 'Manually Reported - Not Detected by Model',
        'description': 'Audible high-pitch squeal during acceleration sequence reported by floor operator',
        'timestamp': '3 hours ago',
        'status': 'New',
        'assigned_to': 'Unassigned',
        'notes': 'Logged manually via floor station terminal. Model flagged as 0.28 anomaly (below 0.70 threshold).'
    },
    {
        'id': 'ALT-8980',
        'machine_id': 'GEN-042',
        'machine_name': 'Auxiliary Generator C3',
        'severity': 'High',
        'source': 'AI Model',
        'description': 'Machine telemetry offline: communication timeout with Modbus gateway',
        'timestamp': '5 hours ago',
        'status': 'In Review',
        'assigned_to': 'Marcus Chen',
        'notes': 'Physical network cable check pending.'
    }
]

# Maintenance tasks matching screenshots
maintenance_tasks = [
    {
        'id': 'TSK-104',
        'machine_id': 'CMP-220',
        'machine_name': 'Air Compressor B2',
        'title': 'Replace drive-end bearing',
        'priority': 'Critical',
        'status': 'Active',
        'assigned_to': 'Morgan Lee',
        'due_date': 'Due today, 14:30',
        'progress': 35,
        'line': 'Line B • Mixing',
        'est_downtime': '45 mins',
        'parts': 'SKF Explorer 6312-2Z, Shell Omala S4 WE 320'
    },
    {
        'id': 'TSK-102',
        'machine_id': 'PMP-102',
        'machine_name': 'Feed Pump B1',
        'title': 'Inspect mechanical seal',
        'priority': 'High',
        'status': 'Pending',
        'assigned_to': 'Avery Morgan',
        'due_date': 'Due tomorrow, 09:00',
        'progress': 0,
        'line': 'Line B • Mixing',
        'est_downtime': '30 mins',
        'parts': 'Burgmann Cartridge Seal M7N'
    },
    {
        'id': 'TSK-098',
        'machine_id': 'MTR-317',
        'machine_name': 'Conveyor Motor A4',
        'title': 'Lubrication route',
        'priority': 'Planned',
        'status': 'Pending',
        'assigned_to': 'Shift Tech Team',
        'due_date': 'Line A • Friday service window',
        'progress': 0,
        'line': 'Line A • Packaging',
        'est_downtime': '15 mins',
        'parts': 'Mobil Polyrex EM'
    },
    {
        'id': 'TSK-089',
        'machine_id': 'PRS-505',
        'machine_name': 'Hydraulic Press C2',
        'title': 'Cylinder seal overhaul & oil flush',
        'priority': 'Critical',
        'status': 'Overdue',
        'assigned_to': 'Morgan Lee',
        'due_date': 'Due yesterday, 18:00',
        'progress': 60,
        'line': 'Line C • Utilities',
        'est_downtime': '2 hours',
        'parts': 'Parker PolyPak 2500, Tellus S2 MX 46'
    },
    {
        'id': 'TSK-085',
        'machine_id': 'FAN-019',
        'machine_name': 'Cooling Exhaust C1',
        'title': 'Filter cleaning & vane balancing',
        'priority': 'High',
        'status': 'Completed',
        'assigned_to': 'David Vance',
        'due_date': 'Completed today, 11:15',
        'progress': 100,
        'line': 'Line C • Utilities',
        'est_downtime': '20 mins',
        'parts': 'Filter media G4 pleated'
    },
    {
        'id': 'TSK-081',
        'machine_id': 'PMP-104',
        'machine_name': 'Coolant Pump A1',
        'title': 'Quarterly vibration baseline calibration',
        'priority': 'Planned',
        'status': 'Completed',
        'assigned_to': 'Avery Morgan',
        'due_date': 'Completed yesterday',
        'progress': 100,
        'line': 'Line A • Packaging',
        'est_downtime': '10 mins',
        'parts': 'VibraMetrics calibration kit'
    }
]

# Users for User Management
users = [
    {
        'id': 'USR-1',
        'name': 'Avery Morgan',
        'email': 'avery@edgevault.io',
        'employee_id': 'EV-2048',
        'role': 'Factory Operator',
        'department': 'Plant Floor - Shift A',
        'status': 'Active',
        'last_login': 'Just now'
    },
    {
        'id': 'USR-2',
        'name': 'Morgan Lee',
        'email': 'morgan.lee@edgevault.io',
        'employee_id': 'EV-1082',
        'role': 'Maintenance Engineer',
        'department': 'Plant 04 Engineering',
        'status': 'Active',
        'last_login': '15 mins ago'
    },
    {
        'id': 'USR-3',
        'name': 'David Vance',
        'email': 'david.vance@edgevault.io',
        'employee_id': 'EV-3310',
        'role': 'Production Supervisor',
        'department': 'Operations Shift A',
        'status': 'Active',
        'last_login': '1 hour ago'
    },
    {
        'id': 'USR-4',
        'name': 'Elena Rostova',
        'email': 'elena.rostova@edgevault.io',
        'employee_id': 'EV-4091',
        'role': 'Plant Manager',
        'department': 'Executive Plant Leadership',
        'status': 'Active',
        'last_login': '2 hours ago'
    },
    {
        'id': 'USR-5',
        'name': 'Marcus Chen',
        'email': 'marcus.chen@edgevault.io',
        'employee_id': 'EV-9001',
        'role': 'System Administrator',
        'department': 'Edge Infrastructure & Telemetry',
        'status': 'Active',
        'last_login': 'Active now'
    }
]

full_data = {
    'machines': machines,
    'alerts': alerts,
    'maintenance_tasks': maintenance_tasks,
    'users': users
}

with open('seed_data.json', 'w', encoding='utf-8') as f:
    json.dump(full_data, f, indent=2)

print('seed_data.json generated successfully!')
print(f'Machines: {len(machines)}, Alerts: {len(alerts)}, Tasks: {len(maintenance_tasks)}, Users: {len(users)}')

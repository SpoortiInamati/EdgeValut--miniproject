# EdgeVault — Persistent Edge Storage for Industrial Machine Data

**EdgeVault** is an enterprise-grade industrial machine monitoring and predictive maintenance SaaS application. It implements an in-memory key-value store with durable write-ahead logging (WAL), multi-tier hybrid caching, real-time telemetry streaming, and machine learning anomaly detection.

Designed under **Theme 7: In-Memory Key-Value Store with Persistence and Eviction** at **KLE Technological University, Hubballi**.

---

## 🏛️ System Architecture: Four Cooperating Engines

The project is structured into four distinct, cooperating architectural engines:

```
┌────────────────────────────────────────────────────────────────────────┐
│                              TCP Ingress                               │
│                   Sensors (PUT)  /  Dashboards (GET)                   │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ Port A
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ OS ENGINE: Concurrency & Request Execution                             │
│ • Bounded Priority Queue (Max-heap with aging)                         │
│ • Worker Thread Pool (Fixed dispatcher)                                │
│ • Synchronization Layer (Reader-Writer Lock, Mutex, Semaphores)        │
└───────────────┬───────────────────────────────────────▲────────────────┘
                │ Port A                                │ Port D
                ▼                                       │
┌───────────────────────────────────────────────────────┴────────────────┐
│ DSA ENGINE: Primary Memory (RAM Key-Value Store)                       │
│ • Custom Chained HashMap (O(1) average lookup)                         │
│ • Doubly-Linked LRU List (HEAD = MRU, TAIL = LRU)                      │
│ • TTL Freshness Manager (Lazy eviction + background sweep)             │
│ • Hybrid Eviction (Algorithm 6: Score = 0.5P + 0.3F + 0.2R + 0.1TTL)   │
└───────────────┬───────────────────────────────────────▲────────────────┘
                │ Port B (log_write)                    │ Port H (priority)
                ▼                                       │
┌───────────────────────────────────────┐ ┌─────────────┴────────────────┐
│ DBMS ENGINE: Secondary Memory (Disk)  │ │ ML ENGINE: Hybrid Anomaly    │
│ • Application-level WAL with fsync    │ │ • Random Forest (100 trees)  │
│ • SQLite Persistent Telemetry Store   │ │ • Isolation Forest           │
│ • Port F: Crash Recovery & Replay     │ │ • Hybrid Risk: H = 0.6R+0.4A │
└───────────────────────────────────────┘ └──────────────────────────────┘
```

---

## 🚀 Key Features

1. **Primary Memory (RAM) — DSA Engine**:
   - Custom Chained HashMap with separate collision chaining (`hash(key) % B`).
   - Doubly linked list tracking access recency for $O(1)$ LRU eviction.
   - Dual-mode TTL expiry (lazy expiration on access + periodic sweeper).
   - Multi-factor hybrid score calculation:
     $$\text{Score} = 0.5P + 0.3F + 0.2R + 0.1\text{TTL}$$

2. **Secondary Memory (Disk) — DBMS Engine**:
   - Application-level Write-Ahead Log (WAL) with `fsync` durability barrier before write acknowledgment.
   - SQLite persistent database storing complete historical sensor readings, machine profiles, work orders, and audit logs.
   - Replay engine on startup to reconstruct cache state from disk.

3. **Hybrid Machine Learning Engine**:
   - Combines supervised Random Forest failure probability $R(x)$ and unsupervised Isolation Forest anomaly score $A(x)$:
     $$H(x) = 0.6 R(x) + 0.4 A(x)$$
   - Trained on 20,000 industrial pump records with high accuracy.
   - ML advises priority ($0 \le P \le 10$) without modifying internal HashMap or LRU node structures directly.

4. **Web SaaS Application & Dashboards**:
   - Modern, responsive pastel user interface.
   - Role-Based Dashboards for:
     - **Factory Operator**: Shift telemetry, operational status, issue reporting.
     - **Maintenance Engineer**: Risk rankings, priority triage, work orders.
     - **Production Supervisor**: Line readiness, availability tracking.
     - **Plant Manager**: Executive fleet analytics, failure rates.
     - **System Administrator**: Full system oversight, user management, audit trails.
   - Starts securely on the **Sign In** screen.

5. **TCP Server & Interactive Client**:
   - Raw TCP server on port `9000` executing the protocol commands: `PUT`, `GET`, `DEL`, `STATS`, `KEYS`, `ALERTS`, `FLUSH`, `RECOVER`, `HELP`.
   - Clear distinction between Primary Memory (RAM) and Secondary Memory (Disk) in both the Web UI and TCP layer.

---

## 📂 Project Structure

```
.
├── backend/
│   ├── models_ml/          # Pre-trained Random Forest, Isolation Forest, and Scaler models
│   ├── routers/            # FastAPI REST API routes (auth, machine, storage, ml, alerts, users, etc.)
│   ├── auth.py             # Salted SHA-256 auth & JWT token management
│   ├── cache.py            # Chained HashMap & Hybrid Storage Cache (Algorithms 5-10)
│   ├── config.py           # Application settings and environment configuration
│   ├── database.py         # SQLAlchemy engine & session manager
│   ├── init_db.py          # Database initializer and 20k dataset seeder
│   ├── main.py             # FastAPI entrypoint and static file mount
│   ├── ml_engine.py        # Hybrid ML prediction engine (0.6R + 0.4A)
│   ├── models.py           # SQLAlchemy relational database tables
│   └── schemas.py          # Pydantic request/response schemas
├── css/                    # Light pastel UI design system stylesheets
├── details/                # Project documentation, specifications, presentations, and dataset
├── js/
│   ├── api.js              # Frontend REST API client
│   ├── app.js              # Client state, dynamic page renderer, and event handlers
│   └── data.js             # Client seed data
├── index.html              # Main single-page application shell
├── requirements.txt        # Python package dependencies
├── server.py               # Full-stack web server launcher (FastAPI + Uvicorn on port 5000)
├── tcp_server.py           # Industrial TCP Engine server on port 9000
├── tcp_demo_client.py      # Automated demonstration client for TCP commands
└── test_backend.py         # Automated integration test suite (19 test cases)
```

---

## 🛠️ Setup & Running

### 1. Requirements
- Python 3.10+
- Dependencies listed in `requirements.txt`:
  ```bash
  pip install -r requirements.txt
  ```

### 2. Run the Full-Stack Web Application
```bash
python server.py
```
- Open browser at: **http://localhost:5000**
- Interactive Swagger API Docs: **http://localhost:5000/docs**

### 3. Run the TCP Server
```bash
python tcp_server.py
```
- Listens on port `9000`. Connect using `telnet localhost 9000` or run the automated demonstration:
  ```bash
  python tcp_demo_client.py --auto
  ```

### 4. Run the Backend Test Suite
```bash
python test_backend.py
```

---

## 👥 Team
- **Spoorti Inamati** (ML Engine)
- **Chandana Naik** (OS Engine)
- **Pramod** (DSA Engine)
- **Bheemangouda** (DBMS Engine)

**Guide**: Priydarshini Patil  
**Department of Computer Science and Engineering, KLE Technological University, Hubballi**

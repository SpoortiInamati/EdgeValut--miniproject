# ⚡ EdgeVault: Persistent Edge Storage & Predictive Maintenance

> **Theme 7: In-Memory Key-Value Store with Persistence and Eviction**
> **KLE Technological University, Hubballi** — Department of Computer Science and Engineering
> *Mini Project Review | Team 9 | Academic Year 2026*

[![Python Version](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![SQLite](https://img.shields.io/badge/SQLite-Persistent_DB-003B57.svg?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Scikit-Learn](https://img.shields.io/badge/scikit--learn-RF_%2B_IF_Engine-F7931E.svg?logo=scikit-learn&logoColor=white)](https://scikit-learn.org/)
[![Web Server](https://img.shields.io/badge/Web_SaaS-Port_5000-purple.svg)]()
[![Integration Tests](https://img.shields.io/badge/Tests-19%2F19%20Passed%20(100%25)-success.svg)]()

---

## 📋 Table of Contents
1. [Project Overview](#-project-overview)
2. [Team & Engine Ownership](#-team--engine-ownership)
3. [Overall System Architecture](#-overall-system-architecture)
4. [Primary vs. Secondary Memory](#-primary-vs-secondary-memory)
5. [The Four Cooperating Engines](#-the-four-cooperating-engines)
6. [Engine Interfaces & Data Flow (Ports A–H)](#-engine-interfaces--data-flow-ports-ah)
7. [Database Schema & ER Diagram (9 Entities)](#-database-schema--er-diagram-9-entities)
8. [Core Algorithms (Algorithms 1–10)](#-core-algorithms-algorithms-110)
9. [Enterprise Web SaaS Platform](#-enterprise-web-saas-platform)
10. [REST API Documentation](#-rest-api-documentation)
11. [Installation & Quick Start](#-installation--quick-start)
12. [Demonstration & Testing](#-demonstration--testing)
13. [Project Directory Structure](#-project-directory-structure)

---

## 🎯 Project Overview

In continuous industrial operations, critical machines (centrifugal pumps, compressors, motors) stream telemetry without interruption—temperature, vibration, pressure, rotational speed (RPM), flow rate, and operational hours. Edge devices monitoring these assets face four primary engineering challenges:

1. **Strict Latency Demands**: Plant operators and triage systems require the latest machine state instantaneously (GET target: **$< 10\text{ ms}$**, achieved **$< 0.1\text{ ms}$** in primary RAM).
2. **Bounded Memory Constraints**: Edge hardware has limited physical RAM. Memory must be bounded with smart score-based eviction; expired entries must never appear live.
3. **Crash Resilience & Zero Data Loss**: Any write acknowledged to an operator or sensor stream must survive abrupt power failure ("**Durable before Acknowledged**").
4. **Predictive Intelligence**: High-risk or anomalous equipment must be identified early and retained longer in cache memory to prioritize critical telemetry.

**EdgeVault** resolves these challenges by uniting **four cooperating engines** into an edge-local hybrid architecture:
- **Operating Systems (OS)**: Multi-threaded request execution, asynchronous ingress, priority queueing, and concurrency control.
- **Data Structures & Algorithms (DSA)**: In-RAM Chained HashMap, Doubly-Linked LRU list, and multi-factor hybrid eviction.
- **Database Management Systems (DBMS)**: Application-level Write-Ahead Logging (WAL) with `fsync`, SQLite storage, checkpoints, and recovery.
- **Machine Learning (ML)**: Random Forest failure risk + Isolation Forest anomaly detection driving cache retention priorities.

---

## 👥 Team & Engine Ownership

**Guide**: Prof. Priydarshini Patil
**Department**: Computer Science and Engineering, KLE Technological University, Hubballi

| Team Member | Engine Ownership | Key Responsibilities |
| :--- | :--- | :--- |
| **Spoorti Inamati** | **Machine Learning (ML) Engine** | Data preprocessing on 20,000 records, Random Forest (100 trees), Isolation Forest (100 trees), Hybrid Risk calculation $H(x) = 0.6R(x) + 0.4A(x)$, priority dispatching. |
| **Chandana Naik** | **Operating Systems (OS) Engine** | Ingress adapter, multi-client worker thread pool, bounded max-heap priority queue with aging, mutex/semaphore synchronization, request audit logging. |
| **Pramod** | **Data Structures & Algorithms (DSA)** | In-memory Chained HashMap (64 buckets), shared `CacheNode`, Doubly-Linked LRU list ($O(1)$ moves), TTL freshness manager, Algorithm 6 hybrid score scoring, Algorithm 7 eviction. |
| **Bheemangouda** | **Database Systems (DBMS) Engine** | Application-level WAL logger with monotonic LSN and checksums, `fsync` durability barrier, SQLite relational store (9 tables), snapshot checkpoints, crash replay. |

---

## 🏛️ Overall System Architecture

EdgeVault maintains strict separation of concerns across its four engines. Live, volatile cache state exists **only in DSA primary RAM memory**, while persistent state, history, WAL records, and checkpoints reside on **DBMS secondary disk storage**.

```mermaid
flowchart TD
    subgraph Clients["Edge Ingress Clients"]
        Sensors["📡 Sensor Feeds\n(High-Frequency Stream)"]
        Operators["💻 Operator Dashboards\n(Web UI / Mobile SPA)"]
    end

    subgraph OS["OS ENGINE — Concurrency & Ingress"]
        Ingress["API Ingress Adapter\n(Async HTTP / REST Endpoint)"]
        Adm["Request Admission & Validation"]
        PQ["Bounded Priority Queue\n(Max-Heap + Aging)"]
        Pool["Worker Thread Pool\n(N Concurrent Workers)"]
        Sync["Synchronization Layer\n(Mutex + RW Locks)"]
        Audit["Request Audit & Observability"]
    end

    subgraph DSA["DSA ENGINE — Primary Memory (RAM)"]
        Map["Custom Chained HashMap\nhash(key) % 64"]
        LRU["Doubly-Linked List\nHEAD = MRU, TAIL = LRU"]
        Node["Shared CacheNode Entry\n(Map & LRU Point to Same Node)"]
        TTL["TTL Freshness Manager\n(Lazy Expiry + Sweeper)"]
        Evict["Algorithm 7 Eviction Policy\nmin(Hybrid Score)"]
    end

    subgraph DBMS["DBMS ENGINE — Secondary Memory (Disk)"]
        WAL["WAL Append Module\n(LSN + MD5 Checksum)"]
        Barrier["Durability Barrier\nos.fsync() Flush"]
        SQLite[("SQLite Local Store\nedgevault.db (9 Tables)")]
        Recovery["Crash Recovery Manager\n(Port F: Ordered Replay)"]
    end

    subgraph ML["ML ENGINE — Predictive Intelligence"]
        RF["Random Forest\n(100 Trees -> R(x))"]
        IF["Isolation Forest\n(100 Trees -> A(x))"]
        Calc["Hybrid Risk Calculator\nH(x) = 0.6R + 0.4A"]
        Prio["Priority Generator\nPriority = H(x) * 10"]
    end

    Sensors -->|POST Telemetry| Ingress
    Operators -->|GET State / Alerts| Ingress
    Ingress --> Adm --> PQ --> Pool --> Sync

    Sync -->|Port A: PUT / GET / DEL| Map
    Map <--> Node <--> LRU
    Node --> TTL
    Node --> Evict

    Map -->|Port B: log_write| WAL
    WAL --> Barrier -->|Durable ACK| SQLite
    SQLite -->|Port F: Startup Replay| Recovery --> Map

    Node -.->|Port C: Readings| Calc
    Calc --> RF & IF
    RF & IF --> Calc --> Prio
    Prio -.->|Port H: Priority Score 0-10| Node

    Map -->|Port D: Cache Hit| Sync
    SQLite -->|Port G: Disk Fallback Miss| Map
    Sync --> Audit --> Ingress
```

---

## 💾 Primary vs. Secondary Memory

A central theme of the project is enforcing a tangible separation between **Primary Memory** and **Secondary Memory**:

| Architectural Dimension | Primary Memory (RAM) | Secondary Memory (Disk Storage) |
| :--- | :--- | :--- |
| **Engine Owner** | **DSA Engine** | **DBMS Engine** |
| **Physical Location** | Volatile System RAM | Persistent Disk (`edgevault.db`) |
| **Core Structures** | Custom Chained HashMap (64 buckets) + Doubly Linked LRU List | Relational SQLite B-Tree tables + Append-Only Log |
| **Capacity Limit** | Strictly bounded (default: 100–150 entries) | Unbounded persistent disk space (20,000+ records) |
| **Observed Latency** | **`0.0 ms – 0.1 ms`** ($O(1)$ in-memory bucket fetch) | **`1.4 ms – 32.4 ms`** (Disk I/O and B-Tree traversal) |
| **Eviction Mechanics** | Minimum Hybrid Score eviction ($\text{Score} = 0.5P + 0.3F + 0.2R + 0.1\text{TTL}$) | No silent eviction; entries preserved in historical audit tables |
| **Read Behavior (GET)** | **Target of first lookup**. If present and valid, returns `CACHE_HIT`. | **Fallback on cache miss**. Fetched from SQLite disk and promoted to RAM. |
| **Write Behavior (PUT)**| Node is updated in RAM **only after** WAL disk `fsync` succeeds. | **Durable before Acknowledged**: Written to WAL with checksum first. |
| **Power-Loss State** | Volatile (cleared upon crash) | Completely preserved; used to rebuild primary RAM on restart. |

---

## ⚙️ The Four Cooperating Engines

### 1. 🖥️ OS Engine (Concurrency & Request Execution)
- **Ingress Adapter**: Ingests incoming sensor feeds and client requests asynchronously; deserializes JSON telemetry payloads.
- **Request Admission Control**: Validates incoming syntax, checks queue boundaries, and assigns baseline priority to prevent thread starvation.
- **Bounded Priority Queue**: Implements an in-memory Max-Heap prioritizing critical machines with dynamic aging:
  $$P_{\text{effective}} = P_{\text{base}} + \alpha \times t_{\text{wait}}$$
- **Worker Thread Pool**: Fixed allocation of concurrent workers processing requests, keeping CPU and context switching predictable.
- **Synchronization Layer**: Queue mutexes, worker semaphores, and Reader-Writer (RW) locks on key-value state (unlimited concurrent readers, exclusive writes).
- **Failure Isolation**: Enforces timeout limits, disconnect isolation, and fixed locking order to prevent deadlocks.

### 2. 🧩 DSA Engine (In-Memory Key-Value Store)
- **Custom Chained HashMap**: Array of 64 buckets using $\text{index} = |\text{hash}(\text{key})| \pmod{64}$ with separate chaining for collision resolution.
- **Shared Entry Node**: A single `CacheNode` object is simultaneously referenced by the HashMap bucket and the Doubly-Linked LRU list, eliminating memory duplication.
- **Doubly Linked List (LRU)**: Sentinel `HEAD` (Most Recently Used) and `TAIL` (Least Recently Used) pointers allowing $O(1)$ reordering on access.
- **TTL Freshness Manager**: Records absolute expiration $\text{expires\_at} = \text{last\_access} + \text{TTL}$. Features lazy expiry upon read and a background sweeper.
- **ML-Aware Eviction (Algorithm 7)**: When capacity is reached, computes the **Hybrid Cache Score** for candidate nodes and evicts the lowest-scoring entry.

### 3. 🗄️ DBMS Engine (Persistence & Recovery)
- **Application-Level WAL**: Dedicated write-ahead log independent of SQLite's internal journaling. Formats every mutation with:
  $$\text{Record} = \langle \text{LSN}, \text{Operation}, \text{Key}, \text{ValuePayload}, \text{TTL}, \text{Checksum}, \text{Timestamp} \rangle$$
- **Durability Barrier (`fsync`)**: Enforces the **"Durable before Acknowledged"** rule. A write is flushed and synced to physical storage with `os.fsync()` before the client receives confirmation.
- **SQLite Local Store**: Embedded relational database (`edgevault.db`) storing historical sensor telemetry, maintenance records, predictions, alerts, and audit logs.
- **Crash Recovery Manager (Port F)**: On startup, reads all committed WAL transactions in LSN order and replays them into the DSA HashMap, restoring cache state without loss.

### 4. 🧠 ML Engine (Predictive Intelligence)
- **Trained on 20,000 Records**: Ground-truth industrial pump maintenance dataset with zero fabricated statistics.
- **Dual Model Architecture**:
  1. **Random Forest Classifier (100 Trees)**: Supervised model outputting failure probability $R(x) \in [0, 1]$ based on historical label patterns.
  2. **Isolation Forest (100 Trees)**: Unsupervised anomaly detector outputting score $A(x) \in [0, 1]$ on scaled numeric features.
- **Hybrid Risk Formulation**:
  $$H(x) = 0.6 \times R(x) + 0.4 \times A(x)$$
  $$\text{Priority} = \text{round}(H(x) \times 10, 1) \quad (\text{Range: } 0.0 \text{ to } 10.0)$$
- **Architectural Boundary ("ML Advises, DSA Decides")**:
  The ML Engine operates asynchronously via **Port C** and **Port H**. It computes risk and sends an updated priority score back to DSA. **The ML Engine never directly accesses or mutates HashMap nodes, buckets, or LRU pointers.**

---

## 🔄 Engine Interfaces & Data Flow (Ports A–H)

The system communication is structured around 8 standardized interface ports:

| Port | Source $\rightarrow$ Target | Message / Content | Protocol / Format |
| :---: | :--- | :--- | :--- |
| **A** | **OS $\rightarrow$ DSA** | Command Request (`PUT(k,v,TTL)`, `GET(k)`, `DEL(k)`) | Internal Method / Memory Pointer |
| **B** | **DSA $\rightarrow$ DBMS** | `log_write(op, key, value, TTL, timestamp)` | Disk WAL Append + `os.fsync()` |
| **C** | **DSA $\rightarrow$ ML** | Machine Telemetry (`machine_id`, sensor readings) | Asynchronous Queue Payload |
| **D** | **DSA $\rightarrow$ OS** | Execution Result (value + freshness source or status) | Response Object |
| **E** | **OS $\rightarrow$ DSA** | Telemetry Inquiries (`STATS`, `KEYS`, `ALERTS`) | Direct Read Query |
| **F** | **DBMS $\rightarrow$ DSA** | Startup Crash Recovery (replayed committed entries) | LSN-ordered stream |
| **G** | **DBMS $\rightarrow$ DSA / ML** | Historical readings, labels, fallback data on miss | SQL query result set |
| **H** | **ML $\rightarrow$ DSA** | Evaluated Machine Priority ($\text{Score} \in [0, 10]$) | Priority Callback |

---

### Sequence Diagram: Ingestion & Write Path (`PUT`)

The following diagram illustrates the lifecycle of a sensor reading entering through Port A, achieving durability through Port B, committing to RAM, and receiving ML evaluation through Ports C & H:

```mermaid
sequenceDiagram
    autonumber
    actor Sensor as 📡 Sensor Client
    participant OS as 🖥️ OS Engine
    participant DSA as 🧩 DSA Engine (RAM)
    participant DBMS as 🗄️ DBMS Engine (Disk)
    participant ML as 🧠 ML Engine

    Sensor->>OS: POST /api/machines/PMP-101/readings {JSON telemetry}
    Note over OS: Validate JSON, check limits,<br/>acquire write lock
    OS->>DSA: Port A: PUT(key, value, TTL)
    DSA->>DBMS: Port B: log_write(PUT, key, value, TTL, ts)
    Note over DBMS: Assign monotonic LSN,<br/>compute MD5 checksum,<br/>append to WAL log
    DBMS->>DBMS: os.fsync() Durability Barrier
    DBMS-->>DSA: ACK (WAL Durable on Disk)

    Note over DSA: Insert into HashMap bucket #36,<br/>add to HEAD of Doubly Linked List,<br/>set expires_at
    DSA->>DBMS: Commit record to SQLite persistent store
    DSA-->>OS: Port D: +OK [INSERTED/UPDATED]
    OS-->>Sensor: HTTP 200 OK (Telemetry Ingested & Persisted)

    Note over OS: Release write lock

    par Asynchronous ML Evaluation
        DSA-)ML: Port C: machine:PMP-101 + telemetry readings
        Note over ML: Standardize features,<br/>Run RF: R(x), Run IF: A(x),<br/>H = 0.6R + 0.4A
        ML-)DSA: Port H: machine:PMP-101 Priority=7.8 (0-10)
        Note over DSA: Update node.priority = 7.8<br/>(Increases retention against eviction)
    end
```

---

### Sequence Diagram: Read Path with Cache Miss & Promotion (`GET`)

```mermaid
sequenceDiagram
    autonumber
    actor Client as 💻 Operator Dashboard
    participant OS as 🖥️ OS Engine
    participant DSA as 🧩 DSA Engine (RAM)
    participant DBMS as 🗄️ DBMS Engine (Disk)

    Client->>OS: GET /api/machines/PMP-101
    OS->>DSA: Port A: GET(key)
    Note over DSA: Calculate hash(key) % 64,<br/>Traverse bucket chain

    alt Case 1: Cache Hit in Primary Memory (RAM)
        Note over DSA: Key found & not expired.<br/>Increment frequency F++,<br/>Move node to MRU HEAD
        DSA-->>OS: Port D: (data, "Hybrid Cache", latency=0.0ms)
        OS-->>Client: HTTP 200 (Source: Hybrid Cache, Latency: 0.0ms)
    else Case 2: Cache Miss / Evicted -> Fallback to Secondary Memory
        Note over DSA: Key not found in bucket or expired
        DSA->>DBMS: Port G: SQL fetch from SQLite WHERE id = ?
        DBMS-->>DSA: Row data (telemetry, priority, ttl)
        Note over DSA: Promote to Primary Memory (Warm-Up):<br/>Insert into HashMap bucket & LRU list
        DSA-->>OS: Port D: (data, "SQLite Persistent", latency=1.38ms)
        OS-->>Client: HTTP 200 (Source: SQLite Persistent, Latency: 1.38ms)
    end
```

---

## 🗃️ Database Schema & ER Diagram (9 Entities)

The persistent database schema is defined with strict foreign keys, timestamps, and database constraints across 9 core entities:

```mermaid
erDiagram
    MACHINE ||--o{ SENSOR_READING : generates
    MACHINE ||--o{ ALERT : triggers
    MACHINE ||--o{ MAINTENANCE_EVENT : undergoes
    MACHINE ||--o{ PREDICTION : receives
    SENSOR_READING ||--o| PREDICTION : evaluated_by
    SENSOR_READING ||--o{ ALERT : causes
    MODEL_VERSION ||--o{ PREDICTION : generates
    CHECKPOINT ||--o{ WAL_LOG : commits

    MACHINE {
        string machine_id PK "e.g. CMP-220"
        string machine_name "Descriptive Name"
        string machine_type "Pump / Compressor"
        string location "Line A / Line B"
        string status "Healthy / Abnormal / Offline"
        float anomaly_score "0.00 to 1.00"
        float priority "0.0 to 10.0"
        datetime created_at
        datetime updated_at
    }

    SENSOR_READING {
        int reading_id PK "Auto Increment"
        string machine_id FK "References MACHINE"
        float temperature "Sensor value (°C)"
        float vibration "Sensor value (mm/s)"
        float pressure "Sensor value (PSI)"
        float flow_rate "Sensor value (m3/h)"
        int rpm "Revolutions Per Minute"
        float operational_hours "Total runtime"
        datetime timestamp "Recorded timestamp"
    }

    PREDICTION {
        int prediction_id PK
        string machine_id FK
        int reading_id FK
        int model_id FK
        float rf_risk "Random Forest R(x)"
        float if_anomaly "Isolation Forest A(x)"
        float hybrid_risk "H(x) = 0.6R + 0.4A"
        float priority "H(x) * 10"
        string predicted_status "Healthy / Abnormal"
        datetime predicted_at
    }

    ALERT {
        string alert_id PK "e.g. ALT-A1B2C3"
        string machine_id FK
        int reading_id FK
        string severity "Critical / High / Medium / Low"
        string source "Model Prediction / Manually Reported"
        string description "Alert triage details"
        string status "New / Acknowledged / Resolved"
        string assigned_to "Engineer Name"
        datetime created_at
        datetime resolved_at
    }

    MAINTENANCE_EVENT {
        string event_id PK "e.g. TSK-101"
        string machine_id FK
        string title "Work order title"
        string priority "Critical / High / Normal"
        string status "Pending / Active / Completed"
        string assigned_to "Lead Technician"
        int progress "0 to 100%"
        datetime created_at
        datetime completed_at
    }

    WAL_LOG {
        int lsn PK "Log Sequence Number"
        string operation "PUT / DEL / CHECKPOINT"
        string key "Target Key"
        text value_payload "JSON Data"
        int ttl "Time to Live"
        string checksum "MD5 hash"
        datetime event_ts "Logged time"
        boolean committed "0 or 1"
        int checkpoint_id FK "Nullable"
    }

    CHECKPOINT {
        int checkpoint_id PK
        int checkpoint_lsn "Committed LSN boundary"
        string snapshot_uri "File URI on disk"
        string checksum "Integrity digest"
        datetime created_at
    }

    MODEL_VERSION {
        int model_id PK
        string algorithm "RF + IF Hybrid"
        string version "2.4.0"
        float accuracy "0.934 (93.4%)"
        text metrics_json "Precision, Recall, F1"
        datetime trained_at
    }

    REQUEST_AUDIT {
        int request_id PK
        string client_id "IP / Auth Token"
        string operation "GET / PUT / DEL"
        string key "Target resource"
        float latency_ms "Execution time"
        string status "OK / CACHE_HIT / SQLITE_FETCH"
        datetime received_at
    }
```

---

## 📐 Core Algorithms (Algorithms 1–10)

EdgeVault implements the full mathematical and procedural algorithmic suite defined in the project specification:

### 🔹 Algorithm 1: Dataset Loading & Preprocessing
Cleans raw telemetry from the 20,000-record dataset (`details/Large_Industrial_Pump_Maintenance_Dataset.csv`), removes duplicate machine records, handles missing telemetry with median imputers, and scales numeric ranges.

### 🔹 Algorithm 2: Feature Extraction
Extracts normalized 6-dimensional vectors for anomaly detection:
$$\mathbf{x} = \big[ \text{Temperature},\, \text{Pressure},\, \text{Vibration},\, \text{Flow Rate},\, \text{RPM},\, \text{Operating Hours} \big]$$

### 🔹 Algorithm 3: Anomaly Detection
Isolation Forest partitions sensor measurements across 100 decision trees. Telemetry isolated near root nodes yields an anomaly score $A(x) > \text{threshold}$, flagging abnormal operation without requiring historical failure labels.

### 🔹 Algorithm 4: Priority Generation
Translates continuous anomaly scoring into a bounded integer/decimal priority:
$$\text{Priority} = \min\big(10.0,\, \max(0.0,\, \text{AnomalyScore} \times 10)\big)$$

### 🔹 Algorithm 5: HashMap Storage with Separate Chaining
Maps arbitrary machine IDs to bucket indices in constant average time:
$$\text{index} = |\text{hash}(\text{key})| \pmod{64}$$
Collisions are appended to an in-memory bucket linked list.

### 🔹 Algorithm 6: Hybrid Cache Score Calculation
The governing scoring mechanism determining retention in primary memory:
$$\text{Score} = 0.5 \times \text{Priority} + 0.3 \times \text{Frequency} + 0.2 \times \text{Recency} + 0.1 \times \text{TTL}$$
- **Priority ($P$)**: Derived from ML risk score ($0.0 \text{ to } 10.0$).
- **Frequency ($F$)**: Counter of GET requests, capped at 100 to prevent cache entrenchment.
- **Recency ($R$)**: Scaled time elapsed since last lookup: $R = \max(0.0, 10.0 - \Delta t_{\text{minutes}})$.
- **TTL Factor ($T$)**: Remaining lifespan ratio: $T = (\text{expires\_at} - \text{now}) / \text{TTL}_{\text{total}} \times 10.0$.

### 🔹 Algorithm 7: Score-Based Eviction
When primary RAM capacity ($N = 100$) is reached:
1. Scan active nodes and compute $\text{Score}_i$.
2. Identify victim node: $v = \arg\min_i (\text{Score}_i)$.
3. Unlink $v$ from its HashMap bucket chain and LRU list.
4. The persistent record remains completely safe on SQLite disk storage.

### 🔹 Algorithm 8: GET Request Processing
1. Compute bucket index $\text{hash}(\text{key}) \pmod{64}$.
2. If key exists and $\text{now} \le \text{expires\_at}$:
   - $F \leftarrow F + 1$, $\text{last\_access} \leftarrow \text{now}$.
   - Move node to `HEAD` of LRU doubly-linked list.
   - Return value with `CACHE_HIT` (Latency: $< 0.1\text{ ms}$).
3. Else (cache miss):
   - Query SQLite persistent disk.
   - Promote fetched record into RAM primary memory.
   - Return value with `SQLITE_FETCH` (Latency: $\sim 1.4\text{ ms}$).

### 🔹 Algorithm 9: PUT Request Processing with WAL
1. Ingress receives telemetry payload.
2. Formulate WAL log record with monotonic LSN and MD5 checksum.
3. Append record to log and invoke `os.fsync()`.
4. Commit write to SQLite persistent tables.
5. Update or insert `CacheNode` in primary memory HashMap and LRU list.
6. Trigger asynchronous scoring on ML Engine (Port C $\rightarrow$ Port H).
7. Return confirmation.

### 🔹 Algorithm 10: Crash Recovery using WAL Replay
1. Triggered on server startup.
2. Read committed transaction records from secondary storage WAL.
3. Re-execute insertions in ascending LSN order.
4. Rebuild the in-memory Chained HashMap and LRU doubly-linked list.
5. Re-establish live cache state prior to client connection admission.

---

## 💻 Enterprise Web SaaS Platform

Designed for plant executives, reliability engineers, and floor technicians:
- **Design System**: Strict light pastel palette (`#F8F9F6`, `#FFFFFF`, `#F0EFF8`, `#A9C7E8`, `#D9D2F0`, `#C8E6D5`, `#F6D5C6`).
- **Authentication**: JWT token-based authentication with salted SHA-256 password hashing.
- **5 Role-Based Dashboards**:
  1. **Factory Operator**: Shift status, real-time machine telemetry, active threshold warnings.
  2. **Maintenance Engineer**: Risk rankings, sensor trends, maintenance work orders.
  3. **Production Supervisor**: Fleet availability, line readiness, scheduled downtime.
  4. **Plant Manager**: High-level failure rates, health distributions, operational ROI.
  5. **System Administrator**: Cache hit rates, memory occupancy, user management, audit logs.

---

## 📡 REST API Documentation

When the web application is running, full interactive API documentation is available at:
- **Swagger UI**: [http://localhost:5000/docs](http://localhost:5000/docs)
- **ReDoc**: [http://localhost:5000/redoc](http://localhost:5000/redoc)

### Summary of REST Endpoints:
| Module | Method | Endpoint | Description |
| :--- | :---: | :--- | :--- |
| **Auth** | `POST` | `/api/auth/login` | Authenticate with email and password, returns JWT |
| | `POST` | `/api/auth/register` | Register employee with role assignment |
| | `GET` | `/api/auth/me` | Fetch active user session and role |
| **Machines**| `GET` | `/api/machines` | List machines with filters (status, line, severity) |
| | `POST` | `/api/machines` | Register machine and run initial ML prediction |
| | `GET` | `/api/machines/{id}` | Machine detail with hybrid storage identification |
| | `POST` | `/api/machines/{id}/readings` | Ingest sensor reading without overwriting history |
| | `GET` | `/api/machines/{id}/history` | Historical time-series telemetry for charts |
| **Storage** | `GET` | `/api/storage/cache/stats` | Cache hit rate, latency, and occupancy metrics |
| | `POST` | `/api/storage/cache/evict` | Trigger manual eviction of lowest-scoring entry |
| | `GET` | `/api/storage/wal/logs` | Fetch tail of Write-Ahead Log journal |
| **ML** | `POST` | `/api/ml/predict` | Evaluate telemetry: $H(x) = 0.6R(x) + 0.4A(x)$ |
| | `GET` | `/api/ml/metrics` | Accuracy (93.4%), Confusion Matrix, Feature Importance |
| **Alerts** | `GET` | `/api/alerts` | Alert queue with status and severity filters |
| | `POST` | `/api/alerts/manual-report` | Report undetected issue (labeled *Not Detected by Model*) |
| | `POST` | `/api/alerts/{id}/resolve` | Acknowledge or resolve an active alert |
| **Tasks** | `GET` | `/api/maintenance/tasks` | Work orders with priority and assignment |
| | `POST` | `/api/maintenance/tasks` | Create work order and update machine status |
| **Users** | `GET` | `/api/users` | List users (System Administrator role required) |

---

## 🚀 Installation & Quick Start

### 1. Prerequisites
- **Python**: Version `3.10`, `3.11`, or `3.12`
- **Operating System**: Windows, macOS, or Linux
- **Git**

### 2. Clone Repository & Install Dependencies
```bash
# Clone the repository
git clone https://github.com/<your-username>/EdgeVault.git
cd EdgeVault

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

# Install required packages
pip install -r requirements.txt
```

### 3. Initialize Persistent Database
The database initialization script automatically creates all tables, seeds 5 pre-configured role users, loads 48 sample machines, and imports all 20,000 pump dataset records:
```bash
python -c "from backend.init_db import init_database; init_database()"
```

### 4. Run the Application Server (Port 5000)
```bash
python server.py
```
Open [http://localhost:5000](http://localhost:5000) in your web browser.

---

## 🧪 Demonstration & Testing

### Running Automated Backend Tests (19/19 Tests)
The comprehensive test suite verifies authentication, RBAC, machine creation, time-series retention, ML hybrid scoring, SQLite queries, alert triage, cache eviction, and recovery:
```bash
python test_backend.py
```

### Pre-Seeded Accounts for Testing:
All pre-seeded demo accounts share the password: `password123`

| Role | Email | Password | Access Scope |
| :--- | :--- | :--- | :--- |
| **Factory Operator** | `avery@edgevault.io` | `password123` | Floor shift telemetry, machine live table |
| **Maintenance Engineer** | `morgan.lee@edgevault.io` | `password123` | Work orders, risk priority ranking, alert resolution |
| **Production Supervisor**| `david.vance@edgevault.io` | `password123` | Line readiness, fleet availability metrics |
| **Plant Manager** | `elena.rostova@edgevault.io` | `password123` | Executive fleet overview, failure distributions |
| **System Administrator** | `marcus.chen@edgevault.io` | `password123` | Full access: user management, storage engine, WAL |

---

## 📁 Project Directory Structure

```
c:\Users\spoorti\Desktop\mini project\
├── backend/
│   ├── models_ml/                     # Persisted scikit-learn models & metrics
│   │   ├── rf_model.joblib            # Trained Random Forest Classifier (100 trees)
│   │   ├── if_model.joblib            # Trained Isolation Forest Detector (100 trees)
│   │   ├── scaler.joblib              # Feature standard scaler
│   │   └── ml_metrics.json            # Model evaluation metrics (93.4% accuracy)
│   ├── routers/                       # FastAPI modular route controllers
│   │   ├── alert_routes.py            # Alert triage & manual reporting
│   │   ├── analytics_routes.py        # SQLite aggregated fleet analytics
│   │   ├── auth_routes.py             # User authentication & JWT sessions
│   │   ├── machine_routes.py          # Machine CRUD, live telemetry & history
│   │   ├── maintenance_routes.py      # Work order execution & progress
│   │   ├── ml_routes.py               # ML inference & metrics endpoints
│   │   ├── storage_routes.py          # Cache stats, eviction & WAL logs
│   │   └── user_routes.py             # RBAC user management
│   ├── auth.py                        # Salted SHA-256 hashing & JWT verification
│   ├── cache.py                       # In-memory Chained HashMap Cache (Algorithms 5-10)
│   ├── config.py                      # Application settings & environment paths
│   ├── database.py                    # SQLAlchemy database engine & session maker
│   ├── init_db.py                     # Database initializer & 20k dataset loader
│   ├── main.py                        # FastAPI application instance & middleware
│   ├── ml_engine.py                   # ML training, feature scaling & prediction logic
│   ├── models.py                      # SQLAlchemy ORM models (9 entities)
│   └── schemas.py                     # Pydantic request/response validation schemas
│
├── css/
│   └── app.css                        # Pure CSS design system (Light Pastel Palette)
├── js/
│   ├── api.js                         # Asynchronous frontend API client (fetch + JWT)
│   ├── app.js                         # Application state management & 5 role dashboards
│   └── data.js                        # Telemetry fallback mock data
├── details/
│   ├── Large_Industrial_Pump_Maintenance_Dataset.csv # 20,000 pump records
│   └── mini_project.txt               # Project specification & algorithm definitions
│
├── edgevault.db                       # Persistent SQLite database file
├── index.html                         # Master Single Page Application shell
├── requirements.txt                   # Project Python dependencies
├── server.py                          # Full-stack web server launcher (Port 5000)
├── test_backend.py                    # 19-test automated backend test suite
└── README.md                          # Comprehensive project documentation
```

---

## 📜 Academic Attribution & License

This project was developed for the **Mini Project Review (Theme 7: In-Memory Key-Value Store with Persistence and Eviction)** at **KLE Technological University, Hubballi**, under the guidance of **Prof. Priydarshini Patil**.

Distributed under the MIT License. See `LICENSE` for more information.

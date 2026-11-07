#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
"""
EdgeVault TCP Server — OS Engine
=================================
Implements the full architecture from the PPT:

  Port A  : TCP Client → OS Engine  →  DSA Engine  (PUT / GET / DEL)
  Port B  : DSA Engine → DBMS Engine               (WAL log_write + fsync)
  Port C  : DSA Engine → ML Engine                 (machine_id + reading)
  Port D  : DSA Engine → OS Engine  →  Client       (result)
  Port E  : Client     → OS Engine  →  DSA          (STATS, KEYS, ALERTS)
  Port F  : DBMS Engine → DSA Engine                (WAL replay on startup)
  Port H  : ML Engine  → DSA Engine                 (priority 0-10)

Primary Memory   = in-RAM Chained HashMap with LRU + TTL
Secondary Memory = SQLite file on disk (edgevault.db)

Commands (telnet localhost 9000):
  PUT <key> <json> [TTL_secs]    — write a machine reading
  GET <key>                      — fetch (cache first, then SQLite)
  DEL <key>                      — delete from cache (stays in SQLite WAL)
  STATS                          — show cache vs SQLite metrics
  KEYS                           — list all live cache keys
  ALERTS                         — list recent anomaly alerts
  FLUSH                          — evict lowest-score cache entry
  RECOVER                        — replay WAL from SQLite (simulate crash recovery)
  HELP                           — show this list
  QUIT / EXIT                    — disconnect
"""

import socket
import threading
import json
import time
import hashlib
import sqlite3
import os
import sys
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple

# ── Paths ────────────────────────────────────────────────────────────────────
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
DB_PATH    = os.path.join(BASE_DIR, "edgevault.db")
WAL_PATH   = os.path.join(BASE_DIR, "tcp_wal.log")   # our own WAL file
TCP_HOST   = "0.0.0.0"
TCP_PORT   = 9000
MAX_CLIENTS = 10

# ── Colour helpers (ANSI) ─────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
CYAN   = "\033[96m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
MAGENTA= "\033[95m"
BLUE   = "\033[94m"
DIM    = "\033[2m"


# ═══════════════════════════════════════════════════════════════════════════════
#  DSA ENGINE — Primary Memory: Chained HashMap + LRU + TTL
# ═══════════════════════════════════════════════════════════════════════════════

class CacheNode:
    """One entry shared by HashMap chain and LRU doubly-linked list (PPT slide 3)."""
    __slots__ = ("key","value","priority","frequency","created_at",
                 "last_access","expires_at","prev","nxt")

    def __init__(self, key: str, value: dict, priority: float = 5.0, ttl: int = 300):
        self.key        = key
        self.value      = value
        self.priority   = max(0.0, min(10.0, float(priority)))
        self.frequency  = 1
        self.created_at = time.time()
        self.last_access= time.time()
        self.expires_at = self.created_at + ttl
        self.prev: Optional["CacheNode"] = None
        self.nxt:  Optional["CacheNode"] = None

    def is_expired(self) -> bool:
        return time.time() > self.expires_at

    # Algorithm 6 components
    def recency_score(self) -> float:
        elapsed = (time.time() - self.last_access) / 60.0
        return max(0.0, 10.0 - elapsed)

    def ttl_factor(self) -> float:
        total  = self.expires_at - self.created_at
        remain = max(0.0, self.expires_at - time.time())
        return round(remain / total * 10.0, 2) if total > 0 else 0.0

    def hybrid_score(self) -> float:
        """Algorithm 6: Score = 0.5P + 0.3F + 0.2R + 0.1TTL"""
        return round(
            0.5 * self.priority +
            0.3 * min(self.frequency, 100) +
            0.2 * self.recency_score() +
            0.1 * self.ttl_factor(), 3)


class DSAEngine:
    """
    DSA ENGINE: In-memory Chained HashMap + LRU doubly-linked list + TTL.
    Primary Memory lives entirely in RAM here.
    """
    BUCKETS = 64   # hash(key) % BUCKETS

    def __init__(self, capacity: int = 100):
        self.capacity  = capacity
        self.table: List[List[CacheNode]] = [[] for _ in range(self.BUCKETS)]
        # LRU sentinel nodes (HEAD = MRU side, TAIL = LRU side)
        self._head = CacheNode("__HEAD__", {})
        self._tail = CacheNode("__TAIL__", {})
        self._head.nxt = self._tail
        self._tail.prev= self._head
        # Metrics
        self.hits   = 0
        self.misses = 0
        self.evictions = 0
        self._lock  = threading.RLock()

    # ── Internal helpers ──────────────────────────────────────────────────────
    def _idx(self, key: str) -> int:
        return abs(hash(key)) % self.BUCKETS

    def _lru_add_front(self, node: CacheNode):
        """Insert node right after HEAD (MRU position)."""
        node.nxt = self._head.nxt
        node.prev= self._head
        self._head.nxt.prev = node
        self._head.nxt      = node

    def _lru_remove(self, node: CacheNode):
        node.prev.nxt = node.nxt
        node.nxt.prev = node.prev

    def _lru_move_front(self, node: CacheNode):
        self._lru_remove(node)
        self._lru_add_front(node)

    def _size(self) -> int:
        return sum(len(b) for b in self.table)

    def _evict_lowest_score(self) -> Optional[str]:
        """Algorithm 7: find node with minimum hybrid_score and remove it."""
        all_nodes = [n for b in self.table for n in b if not n.is_expired()]
        if not all_nodes:
            return None
        victim = min(all_nodes, key=lambda n: n.hybrid_score())
        bucket = self.table[self._idx(victim.key)]
        if victim in bucket:
            bucket.remove(victim)
        self._lru_remove(victim)
        self.evictions += 1
        return victim.key

    # ── Public interface ──────────────────────────────────────────────────────
    def put(self, key: str, value: dict, priority: float = 5.0, ttl: int = 300) -> str:
        """Algorithm 9 (DSA side): commit to HashMap + LRU after WAL ACK."""
        with self._lock:
            idx    = self._idx(key)
            bucket = self.table[idx]
            # Update existing
            for node in bucket:
                if node.key == key:
                    node.value     = value
                    node.priority  = max(0.0, min(10.0, float(priority)))
                    node.frequency+= 1
                    node.last_access = time.time()
                    node.expires_at  = time.time() + ttl
                    self._lru_move_front(node)
                    return "UPDATED"
            # Evict if full
            if self._size() >= self.capacity:
                evicted = self._evict_lowest_score()
            # Insert new
            node = CacheNode(key, value, priority, ttl)
            bucket.append(node)
            self._lru_add_front(node)
            return "INSERTED"

    def get(self, key: str) -> Tuple[Optional[dict], str]:
        """
        Algorithm 8 (cache side only).
        Returns (value_or_None, "CACHE_HIT" | "CACHE_MISS")
        """
        with self._lock:
            idx    = self._idx(key)
            bucket = self.table[idx]
            for node in bucket:
                if node.key == key:
                    if node.is_expired():
                        bucket.remove(node)
                        self._lru_remove(node)
                        self.misses += 1
                        return None, "EXPIRED"
                    node.frequency += 1
                    node.last_access = time.time()
                    self._lru_move_front(node)
                    self.hits += 1
                    return node.value, "CACHE_HIT"
            self.misses += 1
            return None, "CACHE_MISS"

    def delete(self, key: str) -> bool:
        with self._lock:
            idx    = self._idx(key)
            bucket = self.table[idx]
            for node in bucket:
                if node.key == key:
                    bucket.remove(node)
                    self._lru_remove(node)
                    return True
            return False

    def apply_priority(self, key: str, priority: float):
        """Port H: ML sends priority; DSA applies it to its own entry."""
        with self._lock:
            idx = self._idx(key)
            for node in self.table[idx]:
                if node.key == key:
                    node.priority = max(0.0, min(10.0, float(priority)))
                    return True
            return False

    def set_entries_from_replay(self, entries: List[dict]):
        """Port F: DBMS → DSA on startup (WAL replay)."""
        for e in entries:
            self.put(e["key"], e["value"], e.get("priority", 5.0), e.get("ttl", 300))

    def list_keys(self) -> List[dict]:
        with self._lock:
            result = []
            for b in self.table:
                for n in b:
                    if not n.is_expired():
                        result.append({
                            "key":     n.key,
                            "priority": n.priority,
                            "score":   n.hybrid_score(),
                            "freq":    n.frequency,
                            "ttl_rem": max(0, int(n.expires_at - time.time()))
                        })
            return sorted(result, key=lambda x: x["score"], reverse=True)

    def flush_lowest(self) -> Optional[str]:
        with self._lock:
            return self._evict_lowest_score()

    def stats(self) -> dict:
        with self._lock:
            total = self.hits + self.misses
            return {
                "entries":    self._size(),
                "capacity":   self.capacity,
                "hits":       self.hits,
                "misses":     self.misses,
                "hit_rate":   round(self.hits / total * 100, 1) if total else 0.0,
                "evictions":  self.evictions,
                "memory_type":"Primary Memory (RAM — Chained HashMap + LRU)"
            }


# ═══════════════════════════════════════════════════════════════════════════════
#  DBMS ENGINE — Secondary Memory: SQLite + WAL (Write-Ahead Log)
# ═══════════════════════════════════════════════════════════════════════════════

class DBMSEngine:
    """
    DBMS ENGINE: WAL append + fsync durability barrier + SQLite persistence.
    Secondary Memory lives on disk here.
    """
    def __init__(self, db_path: str, wal_path: str):
        self.db_path  = db_path
        self.wal_path = wal_path
        self._lsn     = int(time.time() * 1000)   # log sequence number seed
        self._lock    = threading.Lock()
        self._ensure_wal_table()

    def _conn(self):
        return sqlite3.connect(self.db_path, check_same_thread=False)

    def _ensure_wal_table(self):
        with self._conn() as cx:
            cx.execute("""
                CREATE TABLE IF NOT EXISTS tcp_wal_log (
                    lsn         INTEGER PRIMARY KEY,
                    operation   TEXT    NOT NULL,
                    key         TEXT    NOT NULL,
                    value_json  TEXT,
                    ttl         INTEGER DEFAULT 300,
                    priority    REAL    DEFAULT 5.0,
                    checksum    TEXT,
                    event_ts    TEXT    NOT NULL,
                    committed   INTEGER DEFAULT 0
                )
            """)
            cx.execute("""
                CREATE TABLE IF NOT EXISTS tcp_kv_store (
                    key         TEXT PRIMARY KEY,
                    value_json  TEXT,
                    priority    REAL    DEFAULT 5.0,
                    ttl         INTEGER DEFAULT 300,
                    updated_at  TEXT    NOT NULL
                )
            """)
            cx.commit()

    def _next_lsn(self) -> int:
        self._lsn += 1
        return self._lsn

    def _checksum(self, data: str) -> str:
        return hashlib.md5(data.encode()).hexdigest()[:8]

    def log_write(self, op: str, key: str, value: Optional[dict], ttl: int, priority: float) -> int:
        """Port B: DSA → DBMS. Append WAL record, fsync, return LSN."""
        with self._lock:
            lsn      = self._next_lsn()
            val_str  = json.dumps(value) if value else ""
            chk      = self._checksum(f"{lsn}{op}{key}{val_str}")
            ts       = datetime.utcnow().isoformat()

            # Append to WAL file (simulated fsync)
            with open(self.wal_path, "a", encoding="utf-8") as wf:
                wf.write(json.dumps({
                    "lsn": lsn, "op": op, "key": key,
                    "val": val_str, "ttl": ttl, "pri": priority,
                    "chk": chk, "ts": ts, "committed": False
                }) + "\n")
                wf.flush()
                os.fsync(wf.fileno())   # durability barrier

            # Persist WAL entry in SQLite
            with self._conn() as cx:
                cx.execute("""
                    INSERT OR REPLACE INTO tcp_wal_log
                    (lsn, operation, key, value_json, ttl, priority, checksum, event_ts, committed)
                    VALUES (?,?,?,?,?,?,?,?,0)
                """, (lsn, op, key, val_str, ttl, priority, chk, ts))
                cx.commit()

            return lsn   # ACK to DSA

    def commit(self, lsn: int, key: str, value: Optional[dict], priority: float, ttl: int):
        """Called by DSA after commit → mark WAL committed + update kv_store."""
        with self._lock:
            ts = datetime.utcnow().isoformat()
            with self._conn() as cx:
                cx.execute("UPDATE tcp_wal_log SET committed=1 WHERE lsn=?", (lsn,))
                if value is not None:
                    cx.execute("""
                        INSERT OR REPLACE INTO tcp_kv_store
                        (key, value_json, priority, ttl, updated_at)
                        VALUES (?,?,?,?,?)
                    """, (key, json.dumps(value), priority, ttl, ts))
                else:
                    cx.execute("DELETE FROM tcp_kv_store WHERE key=?", (key,))
                cx.commit()

    def fetch(self, key: str) -> Optional[dict]:
        """Port G (secondary fetch when cache misses): read from SQLite kv_store."""
        with self._conn() as cx:
            row = cx.execute(
                "SELECT value_json, priority, ttl FROM tcp_kv_store WHERE key=?", (key,)
            ).fetchone()
        if row:
            return {"value": json.loads(row[0]) if row[0] else {},
                    "priority": row[1], "ttl": row[2]}
        return None

    def replay_wal(self) -> List[dict]:
        """Port F: on startup read all committed WAL entries → return to DSA."""
        entries = []
        with self._conn() as cx:
            rows = cx.execute("""
                SELECT key, value_json, ttl, priority FROM tcp_kv_store
                ORDER BY rowid
            """).fetchall()
        for row in rows:
            if row[1]:
                entries.append({
                    "key":      row[0],
                    "value":    json.loads(row[1]),
                    "ttl":      row[2],
                    "priority": row[3]
                })
        return entries

    def wal_tail(self, n: int = 8) -> List[dict]:
        with self._conn() as cx:
            rows = cx.execute("""
                SELECT lsn, operation, key, checksum, event_ts, committed
                FROM tcp_wal_log ORDER BY lsn DESC LIMIT ?
            """, (n,)).fetchall()
        return [{"lsn": r[0], "op": r[1], "key": r[2],
                 "chk": r[3], "ts": r[4][:19], "committed": bool(r[5])}
                for r in rows]

    def all_keys_in_sqlite(self) -> List[str]:
        with self._conn() as cx:
            rows = cx.execute("SELECT key FROM tcp_kv_store ORDER BY updated_at DESC").fetchall()
        return [r[0] for r in rows]

    def secondary_stats(self) -> dict:
        with self._conn() as cx:
            kv_count  = cx.execute("SELECT COUNT(*) FROM tcp_kv_store").fetchone()[0]
            wal_count = cx.execute("SELECT COUNT(*) FROM tcp_wal_log").fetchone()[0]
        size_bytes = os.path.getsize(self.db_path) if os.path.exists(self.db_path) else 0
        return {
            "kv_records":   kv_count,
            "wal_entries":  wal_count,
            "db_size_kb":   round(size_bytes / 1024, 1),
            "memory_type":  "Secondary Memory (Disk — SQLite + WAL)"
        }


# ═══════════════════════════════════════════════════════════════════════════════
#  ML ENGINE stub — Port C / H
# ═══════════════════════════════════════════════════════════════════════════════

class MLEngineStub:
    """
    Thin façade over the real ML models already trained.
    Port C: receives reading → returns hybrid priority H = 0.6R + 0.4A.
    Port H: sends priority back to DSA.
    ML NEVER edits HashMap or LRU nodes (PPT constraint).
    """
    def __init__(self):
        self._loaded = False
        self._rf = self._iso = self._scaler = None
        self._try_load()

    def _try_load(self):
        try:
            import joblib
            mp = os.path.join(BASE_DIR, "backend", "models_ml")
            self._rf     = joblib.load(os.path.join(mp, "rf_model.joblib"))
            self._iso    = joblib.load(os.path.join(mp, "if_model.joblib"))
            self._scaler = joblib.load(os.path.join(mp, "scaler.joblib"))
            self._loaded = True
        except Exception:
            self._loaded = False

    def score(self, reading: dict) -> Tuple[float, float, float]:
        """Returns (R, A, H) where H = 0.6R + 0.4A."""
        import numpy as np
        FEATURES = ["Temperature","Vibration","Pressure","Flow_Rate","RPM","Operational_Hours"]
        row = [reading.get(f, reading.get(f.lower(), 0.0)) for f in FEATURES]
        if not self._loaded or all(v == 0 for v in row):
            # heuristic fallback
            temp = float(reading.get("temperature", reading.get("Temperature", 70)))
            vib  = float(reading.get("vibration",   reading.get("Vibration",   3.5)))
            R = min(1.0, max(0.0, (temp - 60) / 40 * 0.6 + vib / 10 * 0.4))
            A = min(1.0, max(0.0, vib / 12))
        else:
            import warnings
            X = np.array([row])
            Xs = self._scaler.transform(X)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                R  = float(self._rf.predict_proba(Xs)[0][1])
                sc = self._iso.score_samples(Xs)[0]
                A  = float(max(0, min(1, (sc + 0.5) / 1.0)))
        H = round(0.6 * R + 0.4 * A, 4)
        return round(R, 4), round(A, 4), H


# ═══════════════════════════════════════════════════════════════════════════════
#  OS ENGINE — TCP ingress, thread pool, request queue, synchronisation
# ═══════════════════════════════════════════════════════════════════════════════

class EdgeVaultTCPServer:
    """
    OS ENGINE:
      - TCP ingress adapter  (parse command + JSON)
      - Thread pool          (worker threads)
      - Priority queue       (bounded max-heap via semaphore)
      - RW lock via threading.RLock
      - Audit log            (request_id, latency)
    """
    BANNER = (
        "\r\n"
        "==================================================================\r\n"
        "   EdgeVault TCP Server  --  OS / DSA / DBMS / ML Engine\r\n"
        "   Primary Memory  : RAM  Chained HashMap + LRU  (DSA Engine)\r\n"
        "   Secondary Memory: Disk SQLite + WAL file      (DBMS Engine)\r\n"
        "   Port: 9000      Type HELP for commands\r\n"
        "==================================================================\r\n"
    )

    def __init__(self):
        self.dsa  = DSAEngine(capacity=100)
        self.dbms = DBMSEngine(DB_PATH, WAL_PATH)
        self.ml   = MLEngineStub()
        self._audit: List[dict] = []
        self._alerts: List[dict] = []
        self._audit_lock = threading.Lock()
        self._semaphore  = threading.Semaphore(MAX_CLIENTS)
        self._startup_replay()

    def _startup_replay(self):
        """Port F: DBMS → DSA on startup."""
        entries = self.dbms.replay_wal()
        if entries:
            self.dsa.set_entries_from_replay(entries)
            print(f"[STARTUP] WAL replay: {len(entries)} entries loaded into primary memory.")
        else:
            print("[STARTUP] WAL replay: cache empty (fresh start).")

    # ── Command handlers ──────────────────────────────────────────────────────

    def _cmd_put(self, parts: List[str]) -> str:
        """PUT <key> <json> [ttl_secs]"""
        if len(parts) < 3:
            return f"{RED}ERR usage: PUT <key> <json_object> [ttl_seconds]{RESET}"
        key = parts[1]
        ttl = 300
        if len(parts) >= 4:
            try:
                ttl = int(parts[-1])
                json_str = " ".join(parts[2:-1])
            except ValueError:
                json_str = " ".join(parts[2:])
        else:
            json_str = parts[2]
        try:
            value = json.loads(json_str)
        except json.JSONDecodeError as e:
            return f"{RED}ERR invalid JSON — {e}{RESET}"

        t0 = time.time()

        # Port B: DSA → DBMS — log_write (WAL + fsync)
        priority_before = 5.0
        lsn = self.dbms.log_write("PUT", key, value, ttl, priority_before)

        # DSA commit to HashMap + LRU (port A result)
        result = self.dsa.put(key, value, priority_before, ttl)

        # DBMS mark committed + persist to SQLite kv_store
        self.dbms.commit(lsn, key, value, priority_before, ttl)

        # Port C: DSA → ML (async, non-blocking)
        def ml_feedback():
            try:
                R, A, H = self.ml.score(value)
                priority = round(H * 10, 2)
                # Port H: ML → DSA (priority; ML never edits HashMap directly)
                self.dsa.apply_priority(key, priority)
                # Update SQLite with final priority
                self.dbms.commit(lsn, key, value, priority, ttl)
                if H > 0.65:
                    alert = {
                        "ts":      datetime.utcnow().isoformat()[:19],
                        "key":     key,
                        "R":       R, "A": A, "H": H,
                        "priority": priority,
                        "msg":     f"ANOMALY DETECTED  H={H:.3f}  priority={priority:.1f}/10"
                    }
                    with self._audit_lock:
                        self._alerts.insert(0, alert)
                        if len(self._alerts) > 50:
                            self._alerts.pop()
            except Exception as ex:
                print(f"[ML] error: {ex}")

        threading.Thread(target=ml_feedback, daemon=True).start()

        latency_ms = round((time.time() - t0) * 1000, 2)
        self._log_audit("PUT", key, "OK", latency_ms)

        return (
            f"{GREEN}+OK{RESET}  [{result}]  key={BOLD}{key}{RESET}\n"
            f"  WAL LSN={lsn}  (fsynced → secondary memory)\n"
            f"  Committed to primary memory (HashMap bucket #{self.dsa._idx(key)})\n"
            f"  ML scoring async on port C → priority will update via port H\n"
            f"  Latency: {latency_ms} ms"
        )

    def _cmd_get(self, parts: List[str]) -> str:
        """GET <key>"""
        if len(parts) < 2:
            return f"{RED}ERR usage: GET <key>{RESET}"
        key = parts[1]
        t0  = time.time()

        # Algorithm 8: try primary memory first
        value, source = self.dsa.get(key)
        mem_type = "primary"

        if value is None:
            # Cache miss → fall back to secondary memory (SQLite)
            row = self.dbms.fetch(key)
            if row:
                value    = row["value"]
                source   = "SQLITE_FETCH"
                mem_type = "secondary"
                # Promote back into primary memory (warm-up)
                self.dsa.put(key, value, row["priority"], row["ttl"])
            else:
                self._log_audit("GET", key, "NOT_FOUND",
                                round((time.time()-t0)*1000, 2))
                return f"{RED}-NOT_FOUND  key={key}{RESET}"

        latency_ms = round((time.time() - t0) * 1000, 2)
        self._log_audit("GET", key, source, latency_ms)

        src_colour = GREEN if mem_type == "primary" else YELLOW
        src_label  = (f"{GREEN}PRIMARY MEMORY (RAM — cache hit){RESET}"
                      if mem_type == "primary"
                      else f"{YELLOW}SECONDARY MEMORY (Disk — SQLite fetch, promoted to cache){RESET}")

        return (
            f"{BOLD}+OK{RESET}  key={BOLD}{key}{RESET}\n"
            f"  Source  : {src_label}\n"
            f"  Status  : {src_colour}{source}{RESET}\n"
            f"  Latency : {latency_ms} ms\n"
            f"  Value   : {json.dumps(value, indent=2)}"
        )

    def _cmd_del(self, parts: List[str]) -> str:
        if len(parts) < 2:
            return f"{RED}ERR usage: DEL <key>{RESET}"
        key = parts[1]
        t0  = time.time()
        removed_cache = self.dsa.delete(key)
        lsn = self.dbms.log_write("DEL", key, None, 0, 0.0)
        self.dbms.commit(lsn, key, None, 0.0, 0)
        latency_ms = round((time.time() - t0) * 1000, 2)
        self._log_audit("DEL", key, "OK", latency_ms)
        return (
            f"{GREEN}+OK  DEL{RESET}  key={BOLD}{key}{RESET}\n"
            f"  Primary memory (RAM) removed: {removed_cache}\n"
            f"  WAL DEL record LSN={lsn} persisted to secondary memory\n"
            f"  Latency: {latency_ms} ms"
        )

    def _cmd_stats(self) -> str:
        ps = self.dsa.stats()
        ss = self.dbms.secondary_stats()
        lines = [
            f"\n{BOLD}{CYAN}══ Memory Subsystem Statistics ══{RESET}",
            "",
            f"  {BOLD}PRIMARY MEMORY — {GREEN}RAM  (DSA Engine — Chained HashMap + LRU){RESET}",
            f"  {'Entries':20}: {ps['entries']} / {ps['capacity']}",
            f"  {'Cache Hits':20}: {ps['hits']}",
            f"  {'Cache Misses':20}: {ps['misses']}",
            f"  {'Hit Rate':20}: {ps['hit_rate']} %",
            f"  {'Evictions':20}: {ps['evictions']}",
            "",
            f"  {BOLD}SECONDARY MEMORY — {YELLOW}Disk  (DBMS Engine — SQLite + WAL){RESET}",
            f"  {'KV Records':20}: {ss['kv_records']}",
            f"  {'WAL Entries':20}: {ss['wal_entries']}",
            f"  {'DB Size':20}: {ss['db_size_kb']} KB",
            "",
            f"  {DIM}GET path: primary RAM first → on miss → secondary disk → promote back to RAM{RESET}",
            f"  {DIM}PUT path: WAL + fsync → SQLite commit → HashMap + LRU  (durability before ack){RESET}"
        ]
        return "\n".join(lines)

    def _cmd_keys(self) -> str:
        keys_cache  = self.dsa.list_keys()
        keys_sqlite = self.dbms.all_keys_in_sqlite()
        lines = [
            f"\n{BOLD}{CYAN}══ Keys in Primary Memory (RAM cache) ══{RESET}",
        ]
        if keys_cache:
            for k in keys_cache[:20]:
                lines.append(
                    f"  {GREEN}•{RESET} {BOLD}{k['key']:30}{RESET}"
                    f" score={k['score']:.2f}  pri={k['priority']:.1f}"
                    f"  freq={k['freq']}  ttl={k['ttl_rem']}s"
                )
        else:
            lines.append(f"  {DIM}(empty){RESET}")

        lines += [
            "",
            f"{BOLD}{YELLOW}══ Keys in Secondary Memory (SQLite on disk) ══{RESET}",
        ]
        if keys_sqlite:
            for k in keys_sqlite[:20]:
                tag = f" {GREEN}[also in RAM]{RESET}" if any(c["key"]==k for c in keys_cache) else f" {YELLOW}[disk only]{RESET}"
                lines.append(f"  {YELLOW}•{RESET} {BOLD}{k:30}{RESET}{tag}")
        else:
            lines.append(f"  {DIM}(empty){RESET}")
        return "\n".join(lines)

    def _cmd_alerts(self) -> str:
        lines = [f"\n{BOLD}{RED}══ Recent Anomaly Alerts (ML Engine — Port H) ══{RESET}"]
        with self._audit_lock:
            if self._alerts:
                for a in self._alerts[:10]:
                    lines.append(
                        f"  {RED}⚠{RESET} [{a['ts']}] {BOLD}{a['key']}{RESET}\n"
                        f"       R={a['R']:.3f}  A={a['A']:.3f}  H={a['H']:.3f}"
                        f"  priority={a['priority']:.1f}/10\n"
                        f"       {a['msg']}"
                    )
            else:
                lines.append(f"  {GREEN}No anomalies detected yet.{RESET}")
        return "\n".join(lines)

    def _cmd_flush(self) -> str:
        evicted = self.dsa.flush_lowest()
        if evicted:
            return (
                f"{YELLOW}+OK  FLUSH{RESET}  Evicted lowest-score key={BOLD}{evicted}{RESET}\n"
                f"  Algorithm 7 (min hybrid_score) applied to primary memory.\n"
                f"  Record still safe in secondary memory (SQLite)."
            )
        return f"{DIM}Nothing to evict — primary memory is empty.{RESET}"

    def _cmd_recover(self) -> str:
        entries = self.dbms.replay_wal()
        before  = self.dsa.stats()["entries"]
        self.dsa.set_entries_from_replay(entries)
        after   = self.dsa.stats()["entries"]
        wal     = self.dbms.wal_tail(5)
        lines = [
            f"\n{BOLD}{MAGENTA}══ WAL Crash Recovery (Port F: DBMS → DSA) ══{RESET}",
            f"  Replayed {len(entries)} committed entries from secondary memory (SQLite)",
            f"  Primary memory: {before} → {after} entries restored",
            "",
            f"  {BOLD}Last 5 WAL records (secondary memory log):{RESET}"
        ]
        for w in wal:
            committed = f"{GREEN}COMMITTED{RESET}" if w["committed"] else f"{RED}PENDING{RESET}"
            lines.append(
                f"   LSN={w['lsn']}  op={w['op']:3}  key={w['key']:20}"
                f"  chk={w['chk']}  ts={w['ts']}  {committed}"
            )
        return "\n".join(lines)

    def _cmd_help(self) -> str:
        cmds = [
            ("PUT <key> <json> [ttl]", "Write a machine reading to primary+secondary memory"),
            ("GET <key>",              "Read — primary RAM first, then secondary disk"),
            ("DEL <key>",              "Remove from primary, WAL-log in secondary"),
            ("STATS",                  "Compare primary (RAM) vs secondary (disk) stats"),
            ("KEYS",                   "List all keys with their memory location"),
            ("ALERTS",                 "ML engine anomaly alerts (Port H)"),
            ("FLUSH",                  "Force-evict lowest-score entry from primary memory"),
            ("RECOVER",                "Replay WAL from secondary → restore primary memory"),
            ("HELP",                   "Show this list"),
            ("QUIT / EXIT",            "Disconnect"),
        ]
        lines = [f"\n{BOLD}{CYAN}══ EdgeVault TCP Commands ══{RESET}"]
        for cmd, desc in cmds:
            lines.append(f"  {GREEN}{cmd:35}{RESET} — {desc}")
        lines += [
            "",
            f"  {DIM}Example: PUT machine:PMP-101 {{\"temperature\":82,\"vibration\":4.2,\"pressure\":190,\"rpm\":1750,\"flow_rate\":12,\"operational_hours\":3200}}{RESET}",
            f"  {DIM}Example: GET machine:PMP-101{RESET}",
        ]
        return "\n".join(lines)

    def _log_audit(self, op: str, key: str, status: str, latency_ms: float):
        with self._audit_lock:
            self._audit.insert(0, {
                "ts":  datetime.utcnow().isoformat()[:19],
                "op":  op, "key": key, "status": status,
                "ms":  latency_ms
            })
            if len(self._audit) > 200:
                self._audit.pop()

    # ── Client handler (one per connection) ──────────────────────────────────

    def _handle_client(self, conn: socket.socket, addr):
        self._semaphore.acquire()
        try:
            fconn = conn.makefile("rw", encoding="utf-8", newline="\r\n")
            fconn.write(self.BANNER)
            fconn.write(f"Connected from {addr[0]}:{addr[1]}\n")
            fconn.write(f"Type {BOLD}HELP{RESET} for commands.\n\n")
            fconn.write("> ")
            fconn.flush()

            while True:
                try:
                    line = fconn.readline()
                except Exception:
                    break
                if not line:
                    break
                cmd = line.strip()
                if not cmd:
                    fconn.write("> ")
                    fconn.flush()
                    continue

                parts = cmd.split(None, 2)
                verb  = parts[0].upper()

                if verb in ("QUIT", "EXIT", "BYE"):
                    fconn.write(f"{GREEN}Bye!{RESET}\n")
                    fconn.flush()
                    break
                elif verb == "PUT":
                    # re-split to support json with spaces
                    # PUT key jsonbody [ttl]
                    full_parts = cmd.split(None, 2)
                    reply = self._cmd_put(full_parts)
                elif verb == "GET":
                    reply = self._cmd_get(parts)
                elif verb == "DEL":
                    reply = self._cmd_del(parts)
                elif verb == "STATS":
                    reply = self._cmd_stats()
                elif verb == "KEYS":
                    reply = self._cmd_keys()
                elif verb == "ALERTS":
                    reply = self._cmd_alerts()
                elif verb == "FLUSH":
                    reply = self._cmd_flush()
                elif verb == "RECOVER":
                    reply = self._cmd_recover()
                elif verb == "HELP":
                    reply = self._cmd_help()
                else:
                    reply = f"{RED}ERR unknown command '{verb}'. Type HELP.{RESET}"

                fconn.write(reply + "\n\n> ")
                fconn.flush()

        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self._semaphore.release()
            try:
                conn.close()
            except Exception:
                pass
            print(f"[OS] Client disconnected: {addr}")

    # ── Main loop ─────────────────────────────────────────────────────────────

    def run(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((TCP_HOST, TCP_PORT))
        srv.listen(MAX_CLIENTS)
        print("=" * 65)
        print("   EdgeVault TCP Server  --  OS / DSA / DBMS / ML Engine")
        print("   Primary Memory  : RAM  Chained HashMap + LRU  (DSA Engine)")
        print("   Secondary Memory: Disk SQLite + WAL file      (DBMS Engine)")
        print("   Port: 9000      Type HELP for commands")
        print("=" * 65)
        print(f"[OS] TCP Server listening on {TCP_HOST}:{TCP_PORT}")
        print(f"[OS] Primary memory  (RAM) : DSA Engine — Chained HashMap capacity={self.dsa.capacity}")
        print(f"[OS] Secondary memory (Disk): DBMS Engine — SQLite @ {DB_PATH}")
        print(f"[OS] ML Engine: {'LIVE models loaded' if self.ml._loaded else 'heuristic fallback'}")
        print(f"[OS] Connect with:  telnet localhost {TCP_PORT}")
        print()

        while True:
            try:
                conn, addr = srv.accept()
                print(f"[OS] Client connected: {addr}")
                t = threading.Thread(
                    target=self._handle_client,
                    args=(conn, addr),
                    daemon=True
                )
                t.start()
            except KeyboardInterrupt:
                print("\n[OS] Shutting down TCP server.")
                break
            except Exception as e:
                print(f"[OS] Accept error: {e}")

        srv.close()


# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    server = EdgeVaultTCPServer()
    server.run()

"""
EdgeVault E2 Persistence & Recovery Engine.
Provides crash-consistent Write-Ahead Logging (WAL) with CRC32 + os.fsync(),
SQLite WAL-mode checkpointing, idempotent WAL replay, and structured event logging.
Aligned with the EdgeVault reference engine architecture.
"""
import logging
import os
import time
import zlib
import shutil
import sqlite3
import threading
import urllib.parse
from collections import deque
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from backend.config import settings

logger = logging.getLogger("edgevault.wal")


def now_ms() -> int:
    return int(time.time() * 1000)


def kv_encode(m: Dict[str, Any]) -> str:
    parts = []
    for k, v in sorted(m.items()):
        ks = (
            str(k)
            .replace("%", "%25")
            .replace(";", "%3B")
            .replace("=", "%3D")
            .replace("\n", "%0A")
            .replace("\r", "%0D")
            .replace("|", "%7C")
        )
        vs = (
            str(v)
            .replace("%", "%25")
            .replace(";", "%3B")
            .replace("=", "%3D")
            .replace("\n", "%0A")
            .replace("\r", "%0D")
            .replace("|", "%7C")
        )
        parts.append(f"{ks}={vs}")
    return ";".join(parts)


def kv_decode(s: str) -> Dict[str, str]:
    m: Dict[str, str] = {}
    if not s:
        return m
    for part in s.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            m[urllib.parse.unquote(k)] = urllib.parse.unquote(v)
    return m


class PState:
    RAM_STORED = "RAM_STORED"
    PENDING_PERSISTENCE = "PENDING_PERSISTENCE"
    WAL_COMMITTED = "WAL_COMMITTED"
    PERSISTED = "PERSISTED"


PSTATE_ORDER = {
    PState.RAM_STORED: 0,
    PState.PENDING_PERSISTENCE: 1,
    PState.WAL_COMMITTED: 2,
    PState.PERSISTED: 3,
}


SHUTDOWN_MARKER_PAYLOAD = "__EDGEVAULT_CLEAN_SHUTDOWN__"


class Wal:
    """Disk-backed Write-Ahead Log with LSN, CRC32 integrity checksums, unambiguous length+escaped framing, fsync, read-back verification, torn-tail truncation, and checkpoint truncation."""

    def __init__(self, path: str):
        self.path = str(path)
        self.lock = threading.Lock()
        self.f = None
        self.next_lsn = 1
        self.entries_count = 0
        self.bytes_count = 0
        self.last_off = 0
        self.last_len = 0
        self.last_lsn_written = 0
        self.corrupt_count = 0

    @staticmethod
    def _escape_payload(payload: str) -> str:
        return (
            payload.replace("\\", "\\\\")
            .replace("|", "\\|")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )

    @staticmethod
    def _unescape_payload(escaped: str) -> Tuple[str, bool]:
        out: List[str] = []
        i = 0
        n = len(escaped)
        while i < n:
            ch = escaped[i]
            if ch == "\\":
                if i + 1 >= n:
                    return "", False
                nxt = escaped[i + 1]
                if nxt == "\\":
                    out.append("\\")
                elif nxt == "|":
                    out.append("|")
                elif nxt == "n":
                    out.append("\n")
                elif nxt == "r":
                    out.append("\r")
                else:
                    return "", False
                i += 2
            else:
                out.append(ch)
                i += 1
        return "".join(out), True

    @staticmethod
    def _split_unescaped_pipes(line: str) -> List[str]:
        parts: List[str] = []
        buf: List[str] = []
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            if ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(line[i + 1])
                i += 2
            elif ch == "|":
                parts.append("".join(buf))
                buf = []
                i += 1
            else:
                buf.append(ch)
                i += 1
        parts.append("".join(buf))
        return parts

    @staticmethod
    def _parse_line(raw_line: bytes) -> Optional[Dict[str, Any]]:
        if not raw_line.endswith(b"\n"):
            return None
        try:
            text = raw_line[:-1].rstrip(b"\r").decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return None
        if not text:
            return None
        parts = Wal._split_unescaped_pipes(text)
        if len(parts) != 3:
            return None
        lsn_s, crc_hex, encoded_field = parts
        try:
            lsn = int(lsn_s)
        except ValueError:
            return None
        body = f"{lsn}|{encoded_field}".encode("utf-8")
        calc_crc = f"{(zlib.crc32(body) & 0xFFFFFFFF):08x}"
        if calc_crc.lower() != crc_hex.lower():
            return None

        if encoded_field.startswith("len="):
            colon_idx = encoded_field.find(":")
            if colon_idx == -1:
                return None
            try:
                expected_len = int(encoded_field[4:colon_idx])
            except ValueError:
                return None
            escaped = encoded_field[colon_idx + 1 :]
            payload, ok = Wal._unescape_payload(escaped)
            if not ok or len(payload.encode("utf-8")) != expected_len:
                return None
        else:
            payload = encoded_field

        return {
            "lsn": lsn,
            "crc_hex": crc_hex.lower(),
            "payload": payload,
            "valid": True,
            "is_shutdown_marker": payload == SHUTDOWN_MARKER_PAYLOAD,
        }

    @staticmethod
    def inspect(path: str) -> Dict[str, Any]:
        """Inspects WAL framing and distinguishes torn tails from mid-log corruption and clean shutdowns."""
        if not os.path.exists(path):
            return {
                "valid_entries": [],
                "data_entries": [],
                "bad_count": 0,
                "bad_records": [],
                "torn_tail": False,
                "midlog_corruption": False,
                "truncate_offset": None,
                "clean_shutdown": False,
                "file_size": 0,
            }

        records: List[Dict[str, Any]] = []
        file_size = os.path.getsize(path)
        with open(path, "rb") as f:
            while True:
                off = f.tell()
                raw_line = f.readline()
                if not raw_line:
                    break
                if raw_line in (b"\n", b"\r\n"):
                    continue
                parsed = Wal._parse_line(raw_line)
                records.append({"offset": off, "end": f.tell(), "parsed": parsed})

        bad_indices = [idx for idx, r in enumerate(records) if r["parsed"] is None]
        bad_records = [{"index": idx, "offset": records[idx]["offset"], "end": records[idx]["end"]} for idx in bad_indices]
        valid_entries = [r["parsed"] for r in records if r["parsed"] is not None]
        data_entries = [e for e in valid_entries if not e["is_shutdown_marker"]]

        torn_tail = False
        midlog_corruption = False
        truncate_offset: Optional[int] = None
        if bad_indices:
            first_bad_idx = bad_indices[0]
            has_valid_after = any(r["parsed"] is not None for r in records[first_bad_idx + 1 :])
            if has_valid_after:
                midlog_corruption = True
            else:
                torn_tail = True
                truncate_offset = records[first_bad_idx]["offset"]

        clean_shutdown = bool(
            not torn_tail
            and not midlog_corruption
            and len(records) > 0
            and records[-1]["parsed"] is not None
            and records[-1]["parsed"]["is_shutdown_marker"]
        )

        return {
            "valid_entries": valid_entries,
            "data_entries": data_entries,
            "bad_count": len(bad_indices),
            "bad_records": bad_records,
            "torn_tail": torn_tail,
            "midlog_corruption": midlog_corruption,
            "truncate_offset": truncate_offset,
            "clean_shutdown": clean_shutdown,
            "file_size": file_size,
        }

    @staticmethod
    def read_all(path: str) -> Tuple[List[Dict[str, Any]], int]:
        info = Wal.inspect(path)
        return info["data_entries"], info["bad_count"]

    def open(self) -> bool:
        with self.lock:
            if self.f:
                return True
            self._open_unlocked()
            return True

    def _open_unlocked(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
        info = self.inspect(self.path)
        valid = info["valid_entries"]
        self.corrupt_count = info["bad_count"]
        self.entries_count = len(info["data_entries"])
        self.next_lsn = 1
        for e in valid:
            if e["lsn"] >= self.next_lsn:
                self.next_lsn = e["lsn"] + 1
        self.f = open(self.path, "a+b")
        self.f.seek(0, os.SEEK_END)
        self.bytes_count = self.f.tell()

    def truncate_torn_tail(self, offset: int) -> bool:
        """Truncates an incomplete/corrupt record strictly at the WAL tail."""
        with self.lock:
            if self.f:
                self.f.flush()
                self.f.close()
                self.f = None
            os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
            with open(self.path, "r+b") as tf:
                tf.truncate(max(0, int(offset)))
                tf.flush()
                try:
                    os.fsync(tf.fileno())
                except OSError:
                    pass
            self._open_unlocked()
            return True

    def close(self):
        with self.lock:
            if self.f:
                try:
                    self.f.flush()
                    self.f.close()
                except OSError as exc:
                    logger.debug("WAL close error: %s", exc)
                self.f = None

    def is_open(self) -> bool:
        with self.lock:
            return self.f is not None

    def append(self, payload: str) -> int:
        with self.lock:
            if not self.f:
                self._open_unlocked()
            lsn = self.next_lsn
            raw_bytes = payload.encode("utf-8")
            escaped = self._escape_payload(payload)
            encoded_field = f"len={len(raw_bytes)}:{escaped}"
            body = f"{lsn}|{encoded_field}".encode("utf-8")
            crc_hex = f"{(zlib.crc32(body) & 0xFFFFFFFF):08x}"
            line = f"{lsn}|{crc_hex}|{encoded_field}\n".encode("utf-8")
            self.last_off = self.bytes_count
            self.last_len = len(line)
            self.last_lsn_written = lsn
            self.f.write(line)
            self.next_lsn += 1
            if payload != SHUTDOWN_MARKER_PAYLOAD:
                self.entries_count += 1
            self.bytes_count += len(line)
            return lsn

    def append_shutdown_marker(self) -> int:
        return self.append(SHUTDOWN_MARKER_PAYLOAD)

    def sync(self) -> bool:
        with self.lock:
            if not self.f:
                return False
            self.f.flush()
            try:
                os.fsync(self.f.fileno())
            except OSError:
                pass
            return True

    def verify(self, lsn: int) -> bool:
        with self.lock:
            if not os.path.exists(self.path):
                return False
            if lsn == self.last_lsn_written and self.last_len > 0:
                with open(self.path, "rb") as rf:
                    rf.seek(self.last_off)
                    parsed = self._parse_line(rf.read(self.last_len))
                    if parsed and parsed["lsn"] == lsn:
                        return True
            info = self.inspect(self.path)
            return any(e["lsn"] == lsn for e in info["valid_entries"])

    def truncate_through(self, lsn: int) -> bool:
        with self.lock:
            if not self.f:
                return False
            self.f.flush()
            info = self.inspect(self.path)
            if info["midlog_corruption"]:
                return False
            valid = info["valid_entries"]
            tmp = self.path + ".tmp"
            kept = 0
            nb = 0
            with open(tmp, "wb") as o:
                for e in valid:
                    if e["lsn"] > lsn:
                        raw_bytes = e["payload"].encode("utf-8")
                        escaped = self._escape_payload(e["payload"])
                        encoded_field = f"len={len(raw_bytes)}:{escaped}"
                        body = f"{e['lsn']}|{encoded_field}".encode("utf-8")
                        crc_hex = f"{(zlib.crc32(body) & 0xFFFFFFFF):08x}"
                        line = f"{e['lsn']}|{crc_hex}|{encoded_field}\n".encode("utf-8")
                        o.write(line)
                        if not e["is_shutdown_marker"]:
                            kept += 1
                        nb += len(line)
                o.flush()
                try:
                    os.fsync(o.fileno())
                except OSError:
                    pass
            self.f.close()
            os.replace(tmp, self.path)
            self.f = open(self.path, "a+b")
            self.f.seek(0, os.SEEK_END)
            self.entries_count = kept
            self.bytes_count = nb
            self.last_len = 0
            return True

    def bump_lsn_at_least(self, lsn: int):
        with self.lock:
            if lsn + 1 > self.next_lsn:
                self.next_lsn = lsn + 1

    def last_lsn(self) -> int:
        with self.lock:
            return self.next_lsn - 1


class EventLog:
    """Thread-safe ring buffer for engine pipeline & persistence lifecycle events."""

    def __init__(self):
        self.lock = threading.Lock()
        self.ring = deque(maxlen=1500)
        self.unsaved: List[Dict[str, Any]] = []
        self.next_id = 0

    def add(self, ev_type: str, detail: str, level: str = "info") -> int:
        with self.lock:
            self.next_id += 1
            e = {"id": self.next_id, "ts": now_ms(), "type": ev_type, "detail": detail, "level": level}
            self.ring.append(e)
            self.unsaved.append({"id": e["id"], "ts": e["ts"], "type": ev_type, "detail": detail})
            return e["id"]

    def since(self, since_id: int, max_count: int = 400) -> List[Dict[str, Any]]:
        with self.lock:
            evs = [e for e in self.ring if e["id"] > since_id]
            if len(evs) > max_count:
                evs = evs[-max_count:]
            return evs

    def recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.lock:
            return list(self.ring)[-limit:][::-1]

    def take_unsaved(self) -> List[Dict[str, Any]]:
        with self.lock:
            u = self.unsaved
            self.unsaved = []
            return u

    def last_id(self) -> int:
        with self.lock:
            return self.next_id


class SqliteStorageBridge:
    """
    Direct SQLite WAL-mode storage layer for EdgeVault E2 Persistence.
    Shares edgevault.db with SQLAlchemy and guarantees PRAGMA journal_mode=WAL
    and synchronous=FULL with idempotent LSN + record_id replay.
    """

    def __init__(self, path: str, snapshot_dir: Optional[str] = None):
        self.path = str(path)
        if snapshot_dir:
            self.snapshot_dir = str(snapshot_dir)
        elif os.path.abspath(self.path) == os.path.abspath(str(settings.DB_PATH)):
            self.snapshot_dir = str(settings.SNAPSHOT_DIR)
        else:
            self.snapshot_dir = os.path.join(os.path.dirname(os.path.abspath(self.path)), "snapshots")
        self.lock = threading.Lock()
        self.conn: Optional[sqlite3.Connection] = None
        # Deterministic test hooks for simulating SQLite commit failures (Req 3)
        self.fail_next_commits: int = 0
        self.force_fail_commit: bool = False

    @property
    def snap_newest_path(self) -> str:
        return os.path.join(self.snapshot_dir, "edgevault_snap_1.db")

    @property
    def snap_previous_path(self) -> str:
        return os.path.join(self.snapshot_dir, "edgevault_snap_2.db")

    @staticmethod
    def integrity_check(db_path: str) -> bool:
        if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
            return False
        try:
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            try:
                rows = conn.execute("PRAGMA integrity_check;").fetchall()
                return len(rows) == 1 and str(rows[0][0]).lower() == "ok"
            finally:
                conn.close()
        except Exception:
            return False

    def verify_integrity(self) -> bool:
        with self.lock:
            self._ensure_open_unlocked()
            try:
                rows = self.conn.execute("PRAGMA integrity_check;").fetchall()
                return len(rows) == 1 and str(rows[0][0]).lower() == "ok"
            except Exception:
                return False

    def create_verified_snapshot(self) -> Dict[str, Any]:
        """Runs PRAGMA integrity_check, creates a verified SQLite backup, and retains the last 2 verified backups."""
        with self.lock:
            self._ensure_open_unlocked()
            try:
                rows = self.conn.execute("PRAGMA integrity_check;").fetchall()
                if not (len(rows) == 1 and str(rows[0][0]).lower() == "ok"):
                    return {"ok": False, "error": "PRAGMA integrity_check failed on primary DB"}
            except Exception as e:
                return {"ok": False, "error": f"PRAGMA integrity_check error: {e}"}

            os.makedirs(self.snapshot_dir, exist_ok=True)
            tmp_snap = os.path.join(self.snapshot_dir, f"edgevault_snap_tmp_{now_ms()}.db")
            try:
                if os.path.exists(tmp_snap):
                    os.remove(tmp_snap)
                bconn = sqlite3.connect(tmp_snap)
                try:
                    self.conn.backup(bconn)
                    bconn.commit()
                finally:
                    bconn.close()

                if not self.integrity_check(tmp_snap):
                    if os.path.exists(tmp_snap):
                        os.remove(tmp_snap)
                    return {"ok": False, "error": "PRAGMA integrity_check failed on created snapshot"}

                # Rotate last 2 verified snapshots: newest (snap_1) -> previous (snap_2)
                if os.path.exists(self.snap_newest_path) and self.integrity_check(self.snap_newest_path):
                    os.replace(self.snap_newest_path, self.snap_previous_path)
                os.replace(tmp_snap, self.snap_newest_path)

                c = self.conn.cursor()
                c.execute("SELECT value FROM meta WHERE key='checkpoint_lsn'")
                row = c.fetchone()
                ckpt = int(row[0]) if row and row[0] else 0
                return {
                    "ok": True,
                    "snapshot_path": self.snap_newest_path,
                    "previous_snapshot_path": self.snap_previous_path if os.path.exists(self.snap_previous_path) else "",
                    "checkpoint_lsn": ckpt,
                }
            except Exception as e:
                if os.path.exists(tmp_snap):
                    try:
                        os.remove(tmp_snap)
                    except OSError as rm_exc:
                        logger.debug("Failed removing temp snapshot %s: %s", tmp_snap, rm_exc)
                return {"ok": False, "error": str(e)}

    def verify_or_fallback_startup(self) -> Dict[str, Any]:
        """
        Verifies primary DB on startup; if corrupt or missing, loads newest verified snapshot,
        falling back to the previous verified snapshot if the newest fails verification.
        """
        with self.lock:
            primary_exists = os.path.exists(self.path)
            if primary_exists and self.integrity_check(self.path):
                return {"fallback_used": False, "integrity_ok": True, "source": "primary"}

            # Primary DB is corrupt or missing: try snapshots (newest first, then previous)
            if self.conn is not None:
                try:
                    self.conn.close()
                except sqlite3.Error as exc:
                    logger.debug("SQLite close error: %s", exc)
                self.conn = None

            if primary_exists:
                corrupt_bak = f"{self.path}.corrupt.{now_ms()}"
                try:
                    os.replace(self.path, corrupt_bak)
                except OSError as exc:
                    logger.warning("Failed to quarantine corrupt DB %s: %s", self.path, exc)
            for suffix in ("-wal", "-shm"):
                sidecar = self.path + suffix
                if os.path.exists(sidecar):
                    try:
                        os.remove(sidecar)
                    except OSError as exc:
                        logger.debug("Failed removing SQLite sidecar %s: %s", sidecar, exc)

            candidates = [("newest", self.snap_newest_path), ("previous", self.snap_previous_path)]
            newest_failed = False
            for label, snap_path in candidates:
                if self.integrity_check(snap_path):
                    os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
                    shutil.copyfile(snap_path, self.path)
                    self._ensure_open_unlocked()
                    c = self.conn.cursor()
                    c.execute("SELECT value FROM meta WHERE key='checkpoint_lsn'")
                    row = c.fetchone()
                    snap_lsn = int(row[0]) if row and row[0] else 0
                    return {
                        "fallback_used": True,
                        "integrity_ok": True,
                        "source": label,
                        "snapshot_path": snap_path,
                        "snapshot_lsn": snap_lsn,
                        "newest_failed": newest_failed,
                    }
                if label == "newest" and os.path.exists(snap_path):
                    newest_failed = True

            self._ensure_open_unlocked()
            return {"fallback_used": False, "integrity_ok": not primary_exists, "newest_failed": newest_failed, "source": "fresh"}

    def open(self) -> bool:
        with self.lock:
            if self.conn:
                return True
            self._ensure_open_unlocked()
            return True

    def close(self):
        with self.lock:
            if self.conn:
                try:
                    self.conn.close()
                except sqlite3.Error as exc:
                    logger.debug("SQLite close error: %s", exc)
                self.conn = None

    def is_open(self) -> bool:
        with self.lock:
            return self.conn is not None

    def _ensure_open_unlocked(self):
        if not self.conn:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
            self.conn = sqlite3.connect(self.path, timeout=10.0, check_same_thread=False)
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA synchronous=FULL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS wal_log (
                    lsn INTEGER PRIMARY KEY,
                    crc32 TEXT NOT NULL,
                    entry_type TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    applied_ts INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_wal_log_rid ON wal_log(record_id);
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS system_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    detail TEXT
                );
                """
            )
            cols = [row[1] for row in self.conn.execute("PRAGMA table_info(machines);").fetchall()]
            if cols and "active" not in cols:
                self.conn.execute("ALTER TABLE machines ADD COLUMN active INTEGER NOT NULL DEFAULT 1;")
            self.conn.commit()

    def set_checkpoint(self, lsn: int) -> bool:
        with self.lock:
            self._ensure_open_unlocked()
            now = now_ms()
            self.conn.execute(
                "INSERT INTO meta VALUES('checkpoint_lsn', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(lsn),),
            )
            self.conn.execute(
                "INSERT INTO meta VALUES('checkpoint_ts', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(now),),
            )
            self.conn.commit()
            return True

    def checkpoint_lsn(self) -> int:
        with self.lock:
            self._ensure_open_unlocked()
            c = self.conn.cursor()
            c.execute("SELECT value FROM meta WHERE key='checkpoint_lsn'")
            row = c.fetchone()
            return int(row[0]) if row and row[0] else 0

    def checkpoint_ts(self) -> int:
        with self.lock:
            self._ensure_open_unlocked()
            c = self.conn.cursor()
            c.execute("SELECT value FROM meta WHERE key='checkpoint_ts'")
            row = c.fetchone()
            return int(row[0]) if row and row[0] else 0

    def count(self, table: str) -> int:
        with self.lock:
            try:
                self._ensure_open_unlocked()
                c = self.conn.cursor()
                c.execute(f"SELECT COUNT(*) FROM {table}")
                row = c.fetchone()
                return int(row[0]) if row else 0
            except Exception:
                return 0

    def apply(self, lsn: int, crc: str, payload: str) -> int:
        """
        Idempotently applies a WAL entry to SQLite.
        Returns:
          1  -> applied newly
          0  -> duplicate skipped (already applied)
          -1 -> error
        """
        with self.lock:
            self._ensure_open_unlocked()
            k = kv_decode(payload)
            t = k.get("t", "")
            rid = k.get("rid", "")
            now = now_ms()
            now_dt = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")

            try:
                c = self.conn.cursor()
                c.execute(
                    "SELECT 1 FROM wal_log WHERE lsn = ? OR (record_id != '' AND record_id = ? AND entry_type = ?)",
                    (lsn, rid, t),
                )
                if c.fetchone():
                    return 0

                changed = 0
                if t == "M":
                    mid = k.get("id", "")
                    hrs = float(k.get("hrs", 0.0))
                    is_active = int(k.get("active", 1))
                    c.execute(
                        """
                        INSERT INTO machines (
                            id, name, type, line, status, active, anomaly_score, priority,
                            operational_hours, storage, issue_detected, recommendation,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            status=excluded.status,
                            active=excluded.active,
                            anomaly_score=excluded.anomaly_score,
                            priority=excluded.priority,
                            operational_hours=excluded.operational_hours,
                            storage=excluded.storage,
                            issue_detected=excluded.issue_detected,
                            recommendation=excluded.recommendation,
                            updated_at=excluded.updated_at
                        """,
                        (
                            mid,
                            k.get("name", mid),
                            k.get("type", "Centrifugal Pump"),
                            k.get("line", "Line A"),
                            k.get("status", "Healthy"),
                            is_active,
                            float(k.get("anom", 0.1)),
                            float(k.get("prio", 1.0)),
                            hrs,
                            k.get("storage", "Both"),
                            k.get("issue", "Nominal telemetry."),
                            k.get("rec", "Standard operation cycle."),
                            now_dt,
                            now_dt,
                        ),
                    )
                    if k.get("temp") is not None:
                        c.execute(
                            """
                            INSERT INTO machine_readings (
                                machine_id, temperature, vibration, pressure, flow_rate, rpm, operational_hours, timestamp
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                mid,
                                float(k.get("temp", 70.0)),
                                float(k.get("vib", 2.0)),
                                float(k.get("pres", 150.0)),
                                float(k.get("flow", 10.0)),
                                float(k.get("rpm", 1500.0)),
                                hrs,
                                k.get("ts_str", now_dt),
                            ),
                        )
                        reading_id = c.lastrowid
                        if k.get("rf") is not None and k.get("if") is not None:
                            c.execute(
                                """
                                INSERT INTO machine_predictions (
                                    machine_id, reading_id, rf_risk, if_anomaly, hybrid_risk, priority, predicted_status, timestamp
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    mid,
                                    reading_id,
                                    float(k.get("rf", 0.0)),
                                    float(k.get("if", 0.0)),
                                    float(k.get("anom", 0.1)),
                                    float(k.get("prio", 1.0)),
                                    k.get("status", "Healthy"),
                                    now_dt,
                                ),
                            )
                    changed = 1
                elif t == "R":
                    mid = k.get("mid", "")
                    temp = float(k.get("temp", 70.0))
                    vib = float(k.get("vib", 2.0))
                    pres = float(k.get("pres", 150.0))
                    flow = float(k.get("flow", 10.0))
                    rpm = float(k.get("rpm", 1500.0))
                    hrs = float(k.get("hrs", 1000.0))

                    c.execute("SELECT active FROM machines WHERE id = ?", (mid,))
                    mrow = c.fetchone()
                    if mrow and int(mrow[0]) == 1:
                        c.execute(
                            """
                            INSERT INTO machine_readings (
                                machine_id, temperature, vibration, pressure, flow_rate, rpm, operational_hours, timestamp
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (mid, temp, vib, pres, flow, rpm, hrs, k.get("ts_str", now_dt)),
                        )
                        reading_id = c.lastrowid
                        if k.get("status"):
                            c.execute(
                                """
                                UPDATE machines
                                SET status=?, anomaly_score=?, priority=?, operational_hours=?,
                                    issue_detected=?, recommendation=?, updated_at=?
                                WHERE id=?
                                """,
                                (
                                    k.get("status"),
                                    float(k.get("anom", 0.1)),
                                    float(k.get("prio", 1.0)),
                                    hrs,
                                    k.get("issue", "Nominal telemetry."),
                                    k.get("rec", "Standard operation."),
                                    now_dt,
                                    mid,
                                ),
                            )
                        if k.get("rf") is not None and k.get("if") is not None:
                            c.execute(
                                """
                                INSERT INTO machine_predictions (
                                    machine_id, reading_id, rf_risk, if_anomaly, hybrid_risk, priority, predicted_status, timestamp
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    mid,
                                    reading_id,
                                    float(k.get("rf", 0.0)),
                                    float(k.get("if", 0.0)),
                                    float(k.get("anom", 0.1)),
                                    float(k.get("prio", 1.0)),
                                    k.get("status", "Healthy"),
                                    now_dt,
                                ),
                            )
                        changed = 1
                elif t == "D":
                    mid = k.get("id", "") or k.get("key", "")
                    hard = k.get("hard", "0") == "1"
                    if mid:
                        if hard:
                            for child_tbl in (
                                "alerts",
                                "manual_issue_reports",
                                "maintenance_records",
                                "machine_predictions",
                                "machine_readings",
                            ):
                                try:
                                    c.execute(f"DELETE FROM {child_tbl} WHERE machine_id = ?", (mid,))
                                except sqlite3.OperationalError:
                                    pass
                            c.execute("DELETE FROM machines WHERE id = ?", (mid,))
                        else:
                            c.execute(
                                "UPDATE machines SET active = 0, status = 'Offline', updated_at = ? WHERE id = ?",
                                (now_dt, mid),
                            )
                    changed = 1
                elif t == "P":
                    mid = k.get("mid", "")
                    c.execute("SELECT 1 FROM machines WHERE id = ?", (mid,))
                    if c.fetchone():
                        c.execute(
                            """
                            INSERT INTO machine_predictions (
                                machine_id, reading_id, rf_risk, if_anomaly, hybrid_risk, priority, predicted_status, timestamp
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                mid,
                                int(k["reading_id"]) if k.get("reading_id") else None,
                                float(k.get("rf", 0.0)),
                                float(k.get("if", 0.0)),
                                float(k.get("h", 0.0)),
                                float(k.get("prio", 0.0)),
                                k.get("st", "Healthy"),
                                now_dt,
                            ),
                        )
                        changed = 1
                else:
                    changed = 1

                if self.force_fail_commit or self.fail_next_commits > 0:
                    if self.fail_next_commits > 0:
                        self.fail_next_commits -= 1
                    raise sqlite3.OperationalError("Simulated SQLite checkpoint failure")

                c.execute(
                    "INSERT OR IGNORE INTO wal_log (lsn, crc32, entry_type, record_id, payload, applied_ts) VALUES (?, ?, ?, ?, ?, ?)",
                    (lsn, crc, t or "OP", rid or k.get("key", ""), payload, now),
                )
                self.conn.commit()
                return 1 if changed > 0 else 0
            except Exception as e:
                try:
                    self.conn.rollback()
                except sqlite3.Error as rb_exc:
                    logger.debug("SQLite rollback error during apply LSN=%s: %s", lsn, rb_exc)
                print(f"[SqliteStorageBridge] Apply error LSN={lsn}: {e}")
                return -1

    def record_checkpoint_alert(self, machine_id: str, description: str, severity: str = "Critical") -> bool:
        """Persists a checkpoint failure alert if the alerts table & foreign-key machine exist."""
        with self.lock:
            try:
                self._ensure_open_unlocked()
                c = self.conn.cursor()
                c.execute("SELECT id FROM machines WHERE id = ? LIMIT 1", (machine_id,))
                row = c.fetchone()
                if not row:
                    c.execute("SELECT id FROM machines LIMIT 1")
                    row = c.fetchone()
                if not row:
                    return False
                target_mid = row[0]
                alert_id = f"ALT-CKPT-{now_ms() % 1000000}"
                now_dt = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
                c.execute(
                    """
                    INSERT OR IGNORE INTO alerts (
                        id, machine_id, severity, source, description, timestamp, status, assigned_to, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        alert_id,
                        target_mid,
                        severity,
                        "E2 Persistence Checkpoint Monitor",
                        description[:250],
                        "Just now",
                        "New",
                        "System Administrator",
                        now_dt,
                    ),
                )
                self.conn.commit()
                return True
            except Exception:
                try:
                    self.conn.rollback()
                except sqlite3.Error as rb_exc:
                    logger.debug("SQLite rollback error during checkpoint alert: %s", rb_exc)
                return False

    def log_events(self, events: List[Dict[str, Any]]):
        if not events:
            return
        with self.lock:
            try:
                self._ensure_open_unlocked()
                self.conn.executemany(
                    "INSERT INTO system_events(ts, type, detail) VALUES(?, ?, ?)",
                    [(e["ts"], e["type"], e["detail"]) for e in events],
                )
                self.conn.commit()
            except sqlite3.Error as exc:
                logger.warning("Failed to persist event batch: %s", exc)

    def recent_wal_rows(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self.lock:
            try:
                self._ensure_open_unlocked()
                c = self.conn.cursor()
                c.execute(
                    "SELECT lsn, crc32, entry_type, record_id, payload, applied_ts FROM wal_log ORDER BY lsn DESC LIMIT ?",
                    (limit,),
                )
                rows = []
                for lsn, crc, etype, rid, payload, ats in c.fetchall():
                    kv = kv_decode(payload)
                    op = "PUT" if etype in ("M", "R", "K") else ("PRED" if etype == "P" else etype)
                    key = kv.get("id") or kv.get("mid") or kv.get("key") or rid
                    ts_str = datetime.fromtimestamp(ats / 1000.0).strftime("%H:%M:%S") if ats else "--:--:--"
                    rows.append(
                        {
                            "id": f"WAL-{lsn}",
                            "lsn": lsn,
                            "crc32": crc,
                            "op": op,
                            "key": key,
                            "timestamp": ts_str,
                            "time": ts_str,
                            "status": "COMMITTED",
                            "latency": "fsync",
                        }
                    )
                return rows
            except Exception:
                return []

    def snapshot_export(self, file_path: str) -> bool:
        with self.lock:
            try:
                self._ensure_open_unlocked()
                os.makedirs(os.path.dirname(os.path.abspath(file_path)) or ".", exist_ok=True)
                if os.path.exists(file_path):
                    os.remove(file_path)
                backup_conn = sqlite3.connect(file_path)
                self.conn.backup(backup_conn)
                backup_conn.close()
                return True
            except Exception:
                try:
                    shutil.copyfile(self.path, file_path)
                    return True
                except Exception:
                    return False

    def export_report_json(self, recent: int = 20) -> Dict[str, Any]:
        with self.lock:
            self._ensure_open_unlocked()
            now = now_ms()
            tabs = ["machines", "machine_readings", "machine_predictions", "alerts", "wal_log", "system_events"]
            t_counts = {}
            c = self.conn.cursor()
            for t in tabs:
                try:
                    c.execute(f"SELECT COUNT(*) FROM {t}")
                    t_counts[t] = int(c.fetchone()[0])
                except Exception:
                    t_counts[t] = 0
            c.execute("SELECT value FROM meta WHERE key='checkpoint_lsn'")
            row = c.fetchone()
            ckpt = int(row[0]) if row and row[0] else 0
            return {
                "generated_at": now,
                "database": self.path,
                "checkpoint_lsn": ckpt,
                "tables": t_counts,
            }


# Global persistence primitives
wal_file = Wal(str(settings.WAL_PATH))
sqlite_bridge = SqliteStorageBridge(str(settings.DB_PATH))
event_log = EventLog()

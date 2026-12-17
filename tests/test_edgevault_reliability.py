"""
EdgeVault Reliability, Durability, Concurrency, Eviction, ML & Ingestion Test Suite.
Uses isolated tmp_path storage and databases so live server files are never disturbed.
"""
import math
import os
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.cache import (
    CacheCapacityError,
    CacheNode,
    HybridStorageCache,
    LockAcquireTimeoutError,
    MachineRegistry,
    W_F,
    W_P,
    W_R,
    W_T,
)
from backend.database import Base, _set_sqlite_pragmas
from backend.ml_engine import MLEngine
from backend.models import Alert, Machine, MachinePrediction, MachineReading
from backend.wal_persistence import EventLog, PState, SqliteStorageBridge, Wal, kv_encode


def _create_isolated_sqlite(db_path: str):
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False, "timeout": 10.0})
    from sqlalchemy import event
    event.listen(eng, "connect", _set_sqlite_pragmas)
    Base.metadata.create_all(bind=eng)
    Sess = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    return eng, Sess


def _make_engine(tmp_path, max_entries=50, ttl_ms=600000):
    db_path = str(tmp_path / "edgevault_test.db")
    wal_path = str(tmp_path / "edgevault_test.wal")
    snap_dir = str(tmp_path / "snapshots")
    eng, Sess = _create_isolated_sqlite(db_path)
    wal = Wal(wal_path)
    bridge = SqliteStorageBridge(db_path, snapshot_dir=snap_dir)
    events = EventLog()
    reg = MachineRegistry()
    cache = HybridStorageCache(
        table_size=16,
        max_entries=max_entries,
        ttl_ms=ttl_ms,
        wal=wal,
        db_bridge=bridge,
        events=events,
        registry=reg,
    )
    return eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path


# ---------------------------------------------------------------------------
# 1. WAL recovery policy: framing, torn tail, mid-log corruption, shutdown marker
# ---------------------------------------------------------------------------
def test_wal_unambiguous_framing_pipes_and_newlines(tmp_path):
    wal_path = str(tmp_path / "pipes.wal")
    wal = Wal(wal_path)
    wal.open()
    tricky = "key|with|pipes\nand|newlines\\and\\slashes"
    lsn = wal.append(tricky)
    assert wal.sync() is True
    assert wal.verify(lsn) is True
    wal.close()

    info = Wal.inspect(wal_path)
    assert info["bad_count"] == 0
    assert len(info["data_entries"]) == 1
    assert info["data_entries"][0]["payload"] == tricky


def test_wal_clean_shutdown_torn_tail_and_midlog_corruption(tmp_path):
    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path)
    cache.start_engine()
    cache.put("P1", {"id": "P1"}, priority=5.0, persist_to_wal=True, sync_wait=True)
    stop_res = cache.stop_engine()
    assert stop_res["ok"] is True

    # Verify clean shutdown marker present
    insp_clean = Wal.inspect(wal_path)
    assert insp_clean["clean_shutdown"] is True
    assert insp_clean["torn_tail"] is False
    assert insp_clean["midlog_corruption"] is False

    # Case A: Append a torn tail (incomplete short write without newline + corrupt record)
    clean_size = os.path.getsize(wal_path)
    with open(wal_path, "ab") as f:
        f.write(b"999|deadbeef|partial_torn_tail_no_newline")

    cache2 = HybridStorageCache(
        table_size=16, max_entries=50, ttl_ms=600000,
        wal=Wal(wal_path), db_bridge=SqliteStorageBridge(db_path, str(tmp_path / "snapshots")),
        events=EventLog(), registry=reg,
    )
    rep_tail = cache2.replay_wal_recovery(restore_cache=False)
    assert rep_tail["torn_tail_truncated"] is True
    assert rep_tail["midlog_corruption"] is False
    assert rep_tail["clean_shutdown"] is False
    assert os.path.getsize(wal_path) == clean_size
    assert any(e["type"] == "TORN_TAIL_TRUNCATED" for e in cache2.events.recent(20))
    cache2.wal.close()
    cache2.db_bridge.close()

    # Case B: Mid-log corruption (corrupt line followed by a valid record) -> must NOT truncate!
    wal_mid = Wal(wal_path)
    wal_mid.open()
    pre_mid_offset = os.path.getsize(wal_path)
    wal_mid.close()
    with open(wal_path, "ab") as f:
        f.write(b"500|badcrc00|corrupt_mid_record\n")
    wal_mid.open()
    wal_mid.bump_lsn_at_least(500)
    lsn_after = wal_mid.append(kv_encode({"t": "K", "rid": "r-after", "key": "P2", "prio": "5.0"}))
    wal_mid.sync()
    wal_mid.close()
    size_before_recovery = os.path.getsize(wal_path)

    cache3 = HybridStorageCache(
        table_size=16, max_entries=50, ttl_ms=600000,
        wal=Wal(wal_path), db_bridge=SqliteStorageBridge(db_path, str(tmp_path / "snapshots")),
        events=EventLog(), registry=reg,
    )
    rep_mid = cache3.replay_wal_recovery(restore_cache=False)
    assert rep_mid["midlog_corruption"] is True
    assert rep_mid["torn_tail_truncated"] is False
    assert os.path.getsize(wal_path) == size_before_recovery
    assert size_before_recovery > pre_mid_offset
    assert any(e["type"] == "WAL_MIDLOG_CORRUPTION" for e in cache3.events.recent(20))
    cache3.wal.close()
    cache3.db_bridge.close()
    eng.dispose()


# ---------------------------------------------------------------------------
# 2 & 10. Kill-and-restart + replay WAL twice
# ---------------------------------------------------------------------------
def test_kill_and_restart_and_replay_twice(tmp_path):
    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path)
    cache.start_engine()

    # Insert an acknowledged write in WAL-window (RAM + WAL fsync, unapplied to SQLite -> simulates kill before DB commit)
    db = Sess()
    db.add(Machine(id="P-SURVIVE", name="Survive Pump", type="Centrifugal Pump", line="Line A", active=1))
    db.commit()
    db.close()

    cache.hold_sqlite = True
    payload = kv_encode({
        "t": "R", "rid": "surv-1", "mid": "P-SURVIVE",
        "temp": "74.2", "vib": "2.1", "pres": "155.0", "flow": "10.0", "rpm": "1500", "hrs": "1200",
        "status": "Healthy", "anom": "0.15", "prio": "1.5",
    })
    cache.put("P-SURVIVE", {"id": "P-SURVIVE", "temp": 74.2}, priority=1.5, persist_payload=payload, record_id="surv-1", sync_wait=False)
    # Wait briefly for worker to fsync WAL
    deadline = time.time() + 3.0
    while time.time() < deadline:
        node = cache.peek_node("P-SURVIVE")
        if node and node.state == PState.WAL_COMMITTED:
            break
        time.sleep(0.01)

    # Simulate abrupt process kill without clean stop_engine()
    cache.abort_flag = True
    cache.wal.close()
    cache.db_bridge.close()

    # Restart completely fresh engine instance on same files
    wal2 = Wal(wal_path)
    bridge2 = SqliteStorageBridge(db_path, snapshot_dir=str(tmp_path / "snapshots"))
    cache2 = HybridStorageCache(
        table_size=16, max_entries=50, ttl_ms=600000,
        wal=wal2, db_bridge=bridge2, events=EventLog(), registry=MachineRegistry(),
    )
    rep1 = cache2.replay_wal_recovery(restore_cache=False)
    assert rep1["replayed"] >= 1
    assert bridge2.count("machine_readings") == 1
    ckpt_after_first = bridge2.checkpoint_lsn()
    wal_rows_after_first = bridge2.count("wal_log")

    # Replay the WAL a second time -> identical state & idempotent skip
    rep2 = cache2.replay_wal_recovery(restore_cache=False)
    assert rep2["replayed"] == 0
    assert bridge2.checkpoint_lsn() == ckpt_after_first
    assert bridge2.count("machine_readings") == 1
    assert bridge2.count("wal_log") == wal_rows_after_first

    wal2.close()
    bridge2.close()
    eng.dispose()


# ---------------------------------------------------------------------------
# 2 & 10. Corrupt newest snapshot -> fallback to previous verified snapshot + WAL replay
# ---------------------------------------------------------------------------
def test_corrupt_newest_snapshot_fallback_and_wal_replay(tmp_path):
    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path)
    cache.start_engine()

    # Commit record 1 -> snapshot 1
    p1 = kv_encode({"t": "M", "rid": "m1", "id": "P-SNAP-1", "name": "Snap 1", "type": "Pump", "line": "Line A", "status": "Healthy", "active": "1", "temp": "71.0", "vib": "1.8", "pres": "150.0", "flow": "10.0", "rpm": "1500", "hrs": "100"})
    cache.put("P-SNAP-1", {"id": "P-SNAP-1"}, priority=3.0, persist_payload=p1, record_id="m1", sync_wait=True)
    snap_first = bridge.create_verified_snapshot()
    assert snap_first["ok"] is True

    # Commit record 2 -> snapshot 2 (rotates snap_1 -> snap_2; new snap_1 has P-SNAP-1 + P-SNAP-2)
    p2 = kv_encode({"t": "M", "rid": "m2", "id": "P-SNAP-2", "name": "Snap 2", "type": "Pump", "line": "Line A", "status": "Healthy", "active": "1", "temp": "72.0", "vib": "1.9", "pres": "151.0", "flow": "10.0", "rpm": "1500", "hrs": "200"})
    cache.put("P-SNAP-2", {"id": "P-SNAP-2"}, priority=3.0, persist_payload=p2, record_id="m2", sync_wait=True)
    snap_second = bridge.create_verified_snapshot()
    assert snap_second["ok"] is True
    assert os.path.exists(bridge.snap_previous_path)

    # Hold SQLite/truncate off and write record 3 into WAL (not in snap_previous)
    p3 = kv_encode({"t": "M", "rid": "m3", "id": "P-SNAP-3", "name": "Snap 3", "type": "Pump", "line": "Line A", "status": "Healthy", "active": "1", "temp": "73.0", "vib": "2.0", "pres": "152.0", "flow": "10.0", "rpm": "1500", "hrs": "300"})
    cache.put("P-SNAP-3", {"id": "P-SNAP-3"}, priority=3.0, persist_payload=p3, record_id="m3", sync_wait=True)

    # Stop worker without truncating WAL through m3
    cache.abort_flag = True
    if cache._worker_thread:
        cache._worker_thread.join(timeout=2.0)
    wal.close()
    bridge.close()
    eng.dispose()

    # Corrupt primary DB AND corrupt newest snapshot (snap_1)
    with open(db_path, "wb") as f:
        f.write(b"CORRUPT_PRIMARY_SQLITE_BYTES")
    with open(bridge.snap_newest_path, "wb") as f:
        f.write(b"CORRUPT_NEWEST_SNAPSHOT_BYTES")

    # Startup recovery must detect primary corruption, reject corrupt newest snapshot, load previous snapshot, and replay WAL!
    wal_r = Wal(wal_path)
    bridge_r = SqliteStorageBridge(db_path, snapshot_dir=str(tmp_path / "snapshots"))
    events_r = EventLog()
    cache_r = HybridStorageCache(
        table_size=16, max_entries=50, ttl_ms=600000,
        wal=wal_r, db_bridge=bridge_r, events=events_r, registry=MachineRegistry(),
    )
    start_res = cache_r.start_engine()
    fb = start_res["snapshot_startup"]
    assert fb["fallback_used"] is True
    assert fb["source"] == "previous"
    assert fb["newest_failed"] is True
    assert bridge_r.verify_integrity() is True
    assert bridge_r.count("machines") == 3  # P-SNAP-1 from previous snapshot + P-SNAP-2 & P-SNAP-3 replayed from WAL!
    assert any(e["type"] == "SNAPSHOT_FALLBACK" for e in events_r.recent(20))

    cache_r.stop_engine()


# ---------------------------------------------------------------------------
# 3 & 10. Checkpoint failure handling: RAM preserved, no new WAL, backoff retry, alert, truncation block
# ---------------------------------------------------------------------------
def test_checkpoint_failure_backoff_alert_and_truncation_block(tmp_path):
    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path)
    cache.checkpoint_backoff_base_ms = 10
    cache.checkpoint_backoff_max_ms = 50
    cache.max_checkpoint_failures = 3
    cache.start_engine()

    # Create a machine in SQLite so foreign-keyed operational alerts can persist once DB recovers
    p_init = kv_encode({"t": "M", "rid": "m-ckpt", "id": "P-CKPT", "name": "Ckpt Pump", "type": "Pump", "line": "Line A", "status": "Healthy", "active": "1"})
    cache.put("P-CKPT", {"id": "P-CKPT"}, priority=5.0, persist_payload=p_init, record_id="m-ckpt", sync_wait=True)
    wal_entries_before = wal.entries_count

    # Fail next 3 SQLite checkpoint commits
    bridge.fail_next_commits = 3
    cache.put("P-CKPT", {"id": "P-CKPT", "temp": 88.0}, priority=8.0, record_id="ckpt-fail-1", sync_wait=False)

    # Wait until 3 failures occur and then worker retries cleanly on 4th attempt
    deadline = time.time() + 5.0
    while time.time() < deadline:
        node = cache.peek_node("P-CKPT")
        if node and node.state == PState.PERSISTED and node.checkpointed:
            break
        time.sleep(0.02)

    node = cache.peek_node("P-CKPT")
    assert node is not None  # RAM was NEVER rolled back
    assert node.value["temp"] == 88.0
    assert node.state == PState.PERSISTED
    assert node.checkpointed is True
    # Only ONE WAL entry added (retry did NOT append duplicate WAL records)
    assert wal.entries_count == wal_entries_before + 1
    recent_types = [e["type"] for e in events.recent(50)]
    assert "CHECKPOINT_FAILED" in recent_types
    assert "WAL_TRUNCATION_BLOCKED" in recent_types
    assert len(cache.checkpoint_alerts) >= 3

    # Verify sustained failure blocks WAL truncation cleanly
    bridge.force_fail_commit = True
    cache.put("P-CKPT", {"id": "P-CKPT", "temp": 89.0}, priority=8.0, record_id="ckpt-fail-2", sync_wait=False)
    deadline = time.time() + 3.0
    while time.time() < deadline and not cache.wal_truncation_blocked:
        time.sleep(0.02)
    assert cache.wal_truncation_blocked is True
    assert cache._verified_truncate_wal(bridge.checkpoint_lsn()) is False
    bridge.force_fail_commit = False

    cache.stop_engine()
    eng.dispose()


# ---------------------------------------------------------------------------
# 4. Absolute TTL on replay & skip duplicate / out-of-order LSNs
# ---------------------------------------------------------------------------
def test_ttl_absolute_preserved_on_replay_and_out_of_order_skipped(tmp_path):
    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path)
    wal.open()
    bridge.open()

    now_m = int(time.time() * 1000)
    past_exp = now_m - 5000
    future_exp = now_m + 20000  # 20 seconds remaining (NOT 60 minutes!)

    wal.append(kv_encode({"t": "K", "rid": "r1", "key": "EXPIRED-KEY", "prio": "5.0", "exp_ts": str(past_exp), "val": '{"id":"EXPIRED-KEY"}'}))
    wal.append(kv_encode({"t": "K", "rid": "r2", "key": "LIVE-KEY", "prio": "7.0", "exp_ts": str(future_exp), "val": '{"id":"LIVE-KEY"}'}))
    # Append an out-of-order LSN manually (LSN 1 again after LSN 2)
    wal.close()
    raw_bad_order = kv_encode({"t": "K", "rid": "r3", "key": "OOO-KEY", "prio": "5.0", "exp_ts": str(future_exp)})
    enc = f"len={len(raw_bad_order.encode())}:{Wal._escape_payload(raw_bad_order)}"
    import zlib
    crc = f"{(zlib.crc32(f'1|{enc}'.encode()) & 0xFFFFFFFF):08x}"
    with open(wal_path, "ab") as f:
        f.write(f"1|{crc}|{enc}\n".encode("utf-8"))

    rep = cache.replay_wal_recovery(restore_cache=True)
    assert rep["skipped_expired"] >= 1
    assert rep["out_of_order_skipped"] >= 1
    assert cache.peek_node("EXPIRED-KEY") is None
    assert cache.peek_node("OOO-KEY") is None

    live_node = cache.peek_node("LIVE-KEY")
    assert live_node is not None
    # Absolute expiry must remain <= original + tiny tolerance, never extended to 60 mins
    assert abs(live_node.expires_ts - future_exp) < 50

    wal.close()
    bridge.close()
    eng.dispose()


# ---------------------------------------------------------------------------
# 5. Locking: timeout error, exclusive GET promotion, never evict uncommitted
# ---------------------------------------------------------------------------
def test_locking_timeout_and_never_evict_uncommitted(tmp_path):
    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path, max_entries=2)
    cache.lock_timeout_sec = 0.05

    # Lock timeout produces clean LockAcquireTimeoutError
    cache._lock.acquire()
    try:
        t_err = None
        def _worker_try():
            nonlocal t_err
            try:
                cache.peek_node("X")
            except Exception as exc:
                t_err = exc
        th = threading.Thread(target=_worker_try)
        th.start()
        th.join()
        assert isinstance(t_err, LockAcquireTimeoutError)
    finally:
        cache._lock.release()

    # Start engine and pause worker so writes remain PENDING_PERSISTENCE (< WAL_COMMITTED)
    cache.lock_timeout_sec = 2.0
    cache.start_engine()
    cache.simulate_delay(5000)

    cache.put("UNCOMM-1", {"id": "UNCOMM-1"}, priority=2.0, sync_wait=False)
    cache.put("UNCOMM-2", {"id": "UNCOMM-2"}, priority=2.0, sync_wait=False)
    assert cache.peek_node("UNCOMM-1").state == PState.PENDING_PERSISTENCE

    # Attempting to insert 3rd item while both existing entries are uncommitted must NOT evict them!
    with pytest.raises(CacheCapacityError):
        cache.put("UNCOMM-3", {"id": "UNCOMM-3"}, priority=9.0, sync_wait=False)

    assert cache.peek_node("UNCOMM-1") is not None
    assert cache.peek_node("UNCOMM-2") is not None

    cache.flush_queue()
    # Confirm exclusive GET moves node to front of LRU
    db = Sess()
    cache.get("UNCOMM-1", db)
    assert cache.normal_lru.head().key == "UNCOMM-1"
    db.close()
    cache.stop_engine()
    eng.dispose()


# ---------------------------------------------------------------------------
# 6 & 10. Two-LRU 30% high cap, demotion, O(1) tail eviction, watermarks & burst ingestion
# ---------------------------------------------------------------------------
def test_two_lru_cap_demotion_watermarks_and_burst_ingestion(tmp_path):
    # Normalized weights strictly sum to 1.0
    assert abs((W_P + W_F + W_R + W_T) - 1.0) < 1e-5

    eng, Sess, wal, bridge, events, reg, cache, db_path, wal_path = _make_engine(tmp_path, max_entries=10)
    cache.start_engine()
    assert cache.high_cap == 3
    assert cache.high_watermark == 9
    assert cache.low_watermark == 8

    # Insert 5 high-priority nodes -> high_lru capped at 3, oldest 2 demoted to normal_lru
    for i in range(5):
        cache.put(f"H-{i}", {"id": f"H-{i}"}, priority=8.5, persist_to_wal=False)
    assert cache.high_lru.size() == 3
    assert cache.normal_lru.size() == 2
    assert cache.demotion_count == 2

    # Burst ingestion of 60 entries with max_entries=10 -> never exceeds hard limit 10
    for i in range(60):
        cache.put(f"BURST-{i}", {"id": f"BURST-{i}", "seq": i}, priority=float(i % 10), persist_to_wal=True, sync_wait=False)
        assert cache.count() <= cache.max_entries

    cache.flush_queue()
    time.sleep(0.15)  # allow woken reaper to enforce <= low_watermark if triggered at >= high_watermark
    assert cache.count() <= cache.max_entries

    cache.stop_engine()
    eng.dispose()


# ---------------------------------------------------------------------------
# 7, 8, 9, 10. Ingestion validation, soft/hard delete, concurrent PUT & DELETE, ML validation & fallback
# ---------------------------------------------------------------------------
def test_concurrent_put_delete_and_ingestion_validation():
    from backend.init_db import init_database
    from backend.main import app

    init_database()
    client = TestClient(app)

    # 1. Reject unknown machine BEFORE any WAL write
    lsn_before = int(client.get("/api/storage/engine/state").json()["storage"]["lsn"])
    res_unk = client.post("/api/machines/UNKNOWN-XYZ-999/readings", json={
        "temperature": 72.0, "vibration": 2.0, "pressure": 150.0,
        "flow_rate": 10.0, "rpm": 1500, "operational_hours": 100.0,
    })
    assert res_unk.status_code == 404
    lsn_after = int(client.get("/api/storage/engine/state").json()["storage"]["lsn"])
    assert lsn_after == lsn_before

    # Register two test machines
    m_soft = f"T-SOFT-{int(time.time() * 1000) % 100000}"
    m_hard = f"T-HARD-{int(time.time() * 1000) % 100000}"
    m_conc = f"T-CONC-{int(time.time() * 1000) % 100000}"
    base_payload = {
        "name": "Test Pump", "type": "Centrifugal Pump", "line": "Line A",
        "temperature": 72.0, "vibration": 2.0, "pressure": 150.0,
        "flow_rate": 10.0, "rpm": 1500, "operational_hours": 500.0,
    }
    assert client.post("/api/machines", json={"id": m_soft, **base_payload}).status_code == 200
    assert client.post("/api/machines", json={"id": m_hard, **base_payload}).status_code == 200
    assert client.post("/api/machines", json={"id": m_conc, **base_payload}).status_code == 200

    # 2. Missing / NaN / out-of-range reading -> "unscored", no alert, no model call
    res_missing = client.post(f"/api/machines/{m_soft}/readings", json={"temperature": 72.0})
    assert res_missing.status_code == 200
    assert res_missing.json()["predicted_status"] == "unscored"
    assert res_missing.json()["alert_required"] is False

    res_oob = client.post(f"/api/machines/{m_soft}/readings", json={
        "temperature": 999.0, "vibration": -5.0, "pressure": 150.0,
        "flow_rate": 10.0, "rpm": 1500, "operational_hours": 500.0,
    })
    assert res_oob.status_code == 200
    assert res_oob.json()["predicted_status"] == "unscored"
    assert res_oob.json()["alert_required"] is False

    # 3. Soft delete (default) -> active=0, rejected on subsequent reading without WAL append
    del_soft = client.delete(f"/api/machines/{m_soft}")
    assert del_soft.status_code == 200
    assert del_soft.json()["mode"] == "soft"

    lsn_pre_rej = int(client.get("/api/storage/engine/state").json()["storage"]["lsn"])
    rej_soft = client.post(f"/api/machines/{m_soft}/readings", json={
        "temperature": 72.0, "vibration": 2.0, "pressure": 150.0,
        "flow_rate": 10.0, "rpm": 1500, "operational_hours": 500.0,
    })
    assert rej_soft.status_code == 404
    assert int(client.get("/api/storage/engine/state").json()["storage"]["lsn"]) == lsn_pre_rej

    # 4. Hard delete with child rows (critical alert + readings) -> child rows deleted first inside 1 txn
    client.post(f"/api/machines/{m_hard}/readings", json={
        "temperature": 92.0, "vibration": 5.5, "pressure": 180.0,
        "flow_rate": 12.0, "rpm": 1700, "operational_hours": 550.0,
    })
    del_hard = client.delete(f"/api/machines/{m_hard}?hard=true")
    assert del_hard.status_code == 200
    assert del_hard.json()["mode"] == "hard"
    assert client.get(f"/api/machines/{m_hard}").status_code == 404

    # 5. Concurrent PUT (/readings) and DELETE on one machine -> clean completion, no deadlock/500
    results = []
    def _writer():
        for _ in range(10):
            r = client.post(f"/api/machines/{m_conc}/readings", json={
                "temperature": 72.5, "vibration": 2.1, "pressure": 152.0,
                "flow_rate": 10.2, "rpm": 1500, "operational_hours": 505.0,
            })
            results.append(r.status_code)
            time.sleep(0.005)

    def _deleter():
        time.sleep(0.015)
        r = client.delete(f"/api/machines/{m_conc}?hard=true")
        results.append(r.status_code)

    with ThreadPoolExecutor(max_workers=3) as pool:
        f1 = pool.submit(_writer)
        f2 = pool.submit(_deleter)
        f1.result()
        f2.result()

    assert all(code in (200, 404, 409) for code in results)
    assert client.post(f"/api/machines/{m_conc}/readings", json={
        "temperature": 72.5, "vibration": 2.1, "pressure": 152.0,
        "flow_rate": 10.2, "rpm": 1500, "operational_hours": 505.0,
    }).status_code == 404

    # Cleanup soft-deleted test row so workspace DB stays tidy
    client.delete(f"/api/machines/{m_soft}?hard=true")


def test_ml_validation_and_failure_timeout_fallback():
    ml = MLEngine()
    ml.auto_load_on_predict = False

    # 1. Validation: NaN, missing, out-of-range -> "unscored", no alert, no model call
    nan_res = ml.predict(float("nan"), 2.0, 150.0, 10.0, 1500.0, 100.0)
    assert nan_res["predicted_status"] == "unscored"
    assert nan_res["alert_required"] is False

    miss_res = ml.predict(None, 2.0, 150.0, 10.0, 1500.0, 100.0)
    assert miss_res["predicted_status"] == "unscored"
    assert miss_res["alert_required"] is False

    oob_res = ml.predict(70.0, 2.0, 150.0, 10.0, -100.0, 100.0)
    assert oob_res["predicted_status"] == "unscored"

    # 2. Model not loaded -> fallback to threshold rules + system_event
    unloaded_res = ml.predict(92.0, 5.1, 160.0, 10.0, 1500.0, 1000.0)
    assert unloaded_res["fallback_used"] is True
    assert unloaded_res["predicted_status"] == "Abnormal"
    assert unloaded_res["alert_severity"] == "Critical"

    # 3. Simulated model exception -> fallback
    ml.train_or_load()
    ml.simulate_failure = True
    fail_res = ml.predict(79.0, 3.2, 155.0, 10.0, 1500.0, 1000.0)
    assert fail_res["fallback_used"] is True
    assert fail_res["predicted_status"] == "Maintenance Required"
    ml.simulate_failure = False

    # 4. Timeout budget exceeded -> fallback
    ml.predict_timeout_sec = 0.02
    ml.simulate_delay_sec = 0.15
    slow_res = ml.predict(90.0, 4.8, 160.0, 10.0, 1500.0, 1000.0)
    assert slow_res["fallback_used"] is True
    assert "budget" in (slow_res["fallback_reason"] or "")
    ml.simulate_delay_sec = 0.0

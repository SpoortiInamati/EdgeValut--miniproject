#!/usr/bin/env python3
"""
EdgeVault E1 (Data Structures) & E2 (WAL + SQLite Persistence + Crash Recovery) Verification Suite.
Verifies full fidelity with the EdgeVault reference engine while maintaining 100% ML & frontend compatibility.
"""
import os
import sys
import time
import tempfile
from fastapi.testclient import TestClient

from backend.cache import CacheNode, DoublyLinkedList, HashMap, HybridStorageCache, hybrid_cache
from backend.wal_persistence import Wal, kv_encode, kv_decode, PState
from backend.database import SessionLocal, engine
from backend.init_db import init_database
from backend.routers.machine_routes import (
    get_machines,
    create_machine,
    get_machine_detail,
    add_sensor_reading,
    get_sensor_history,
    delete_machine,
)
from backend.routers.storage_routes import (
    get_cache_stats,
    get_cache_entries,
    trigger_cache_eviction,
    calculate_hybrid_score,
    simulate_wal_recovery,
    get_wal_logs,
    demonstrate_storage_flow,
    get_engine_state,
    simulate_storage_delay,
    flush_persistence_queue,
    simulate_engine_crash,
    recover_engine_from_wal,
)
from backend.routers.ml_routes import predict_telemetry, get_ml_metrics, get_dataset_records
from backend.routers.kv_routes import execute_command, KVCommandRequest
from backend.schemas import MachineCreate, ReadingCreate, MLPredictionRequest, HybridScoreCalcRequest


def test_e1_hashmap_chaining_and_rehash():
    hm = HashMap(init_buckets=8)
    assert hm.bucket_count() == 8
    nodes = [CacheNode(f"PUMP-{i}", {"v": i}, priority=float(i % 10)) for i in range(10)]
    for n in nodes:
        hm.insert(n)
    assert hm.size() == 10
    assert hm.bucket_count() == 16
    for i in range(10):
        found = hm.find(f"PUMP-{i}")
        assert found is not None and found.value["v"] == i
    erased = hm.erase("PUMP-5")
    assert erased is not None and hm.find("PUMP-5") is None and hm.size() == 9


def test_e1_dll_mru_lru_and_priority_eviction():
    cache = HybridStorageCache(table_size=8, max_entries=3, ttl_ms=600000)
    cache.put("PUMP-A", {"id": "PUMP-A"}, priority=9.5, persist_to_wal=False)
    cache.put("PUMP-B", {"id": "PUMP-B"}, priority=1.0, persist_to_wal=False)
    cache.put("PUMP-C", {"id": "PUMP-C"}, priority=5.0, persist_to_wal=False)
    assert cache.high_lru.head().key == "PUMP-A"
    assert cache.normal_lru.head().key == "PUMP-C"
    assert cache.normal_lru.tail().key == "PUMP-B"

    cache.put("PUMP-D", {"id": "PUMP-D"}, priority=6.0, persist_to_wal=False)
    assert cache.peek_node("PUMP-B") is None, "Lowest priority PUMP-B should be evicted"
    assert cache.peek_node("PUMP-A") is not None, "High priority PUMP-A should survive"
    assert cache.eviction_count == 1


def test_e1_ttl_expired_evicted_first():
    cache = HybridStorageCache(table_size=8, max_entries=2, ttl_ms=600000)
    n1 = cache.put("HIGH-EXPIRED", {"id": "HIGH-EXPIRED"}, priority=10.0, persist_to_wal=False)
    cache.put("LOW-FRESH", {"id": "LOW-FRESH"}, priority=1.0, persist_to_wal=False)
    n1.expires_at = time.time() - 10
    n1.expires_ts = int(n1.expires_at * 1000)

    cache.put("NEW-ITEM", {"id": "NEW-ITEM"}, priority=5.0, persist_to_wal=False)
    assert cache.peek_node("HIGH-EXPIRED") is None, "TTL-expired entry must be evicted first"
    assert cache.peek_node("LOW-FRESH") is not None
    assert cache.expired_count >= 1


def test_e2_wal_crc32_and_corruption_detection():
    with tempfile.TemporaryDirectory() as tmpdir:
        wal_path = os.path.join(tmpdir, "test.wal")
        wal = Wal(wal_path)
        wal.open()
        lsn1 = wal.append(kv_encode({"t": "K", "rid": "r1", "key": "P1"}))
        lsn2 = wal.append(kv_encode({"t": "K", "rid": "r2", "key": "P2"}))
        assert wal.sync() is True
        assert wal.verify(lsn1) is True
        assert wal.verify(lsn2) is True
        wal.close()

        with open(wal_path, "a", encoding="utf-8") as f:
            f.write("99|deadbeef|corrupted_payload\n")

        valid, bad = Wal.read_all(wal_path)
        assert len(valid) == 2
        assert bad == 1


def test_e2_sqlite_wal_mode_and_crash_recovery():
    init_database()
    db = SessionLocal()
    try:
        # 1. SQLite WAL mode verified
        with engine.connect() as conn:
            mode = conn.exec_driver_sql("PRAGMA journal_mode;").scalar()
            assert str(mode).lower() == "wal", f"Expected SQLite WAL mode, got {mode}"

        # 2. ML Engine preserved (0.6*RF + 0.4*IF)
        ml_out = predict_telemetry(
            MLPredictionRequest(
                temperature=86.0, vibration=5.4, pressure=195.0,
                flow_rate=12.5, rpm=1780, operational_hours=5500
            )
        )
        expected_h = round(0.6 * ml_out["rf_risk_probability"] + 0.4 * ml_out["if_anomaly_score"], 3)
        assert abs(ml_out["hybrid_risk_score"] - expected_h) <= 0.002
        metrics = get_ml_metrics()
        assert metrics["total_records"] == 20000

        # 3. Create Machine -> RAM-First -> WAL fsync -> SQLite -> Get Detail -> Add Reading -> History
        test_id = f"TEST-E1E2-{int(time.time() * 1000) % 100000}"
        created = create_machine(
            MachineCreate(
                id=test_id, name="Test E1E2 Pump", type="Centrifugal Pump", line="Line A • Packaging",
                temperature=72.5, vibration=1.9, pressure=155.0, flow_rate=10.5, rpm=1500, operational_hours=2000
            ),
            current_user=None,
            db=db,
        )
        assert created["id"] == test_id
        detail = get_machine_detail(test_id, db=db)
        assert detail["storage_telemetry"]["retrieved_from"] == "Hybrid Cache"
        assert "LSN" in detail["storage_telemetry"]["wal_journal_status"]

        # 4. Storage Delay (RAM first, SQLite pending in queue)
        delay_res = simulate_storage_delay(ms=3000)
        assert delay_res["ok"] is True

        r_res = add_sensor_reading(
            test_id,
            ReadingCreate(
                machine_id=test_id, temperature=74.0, vibration=2.0,
                pressure=158.0, flow_rate=10.8, rpm=1510, operational_hours=2001
            ),
            db=db,
        )
        assert r_res["temperature"] == 74.0
        eng_state = get_engine_state()
        assert eng_state["system"]["worker"]["delay_active"] is True
        assert eng_state["storage"]["queue_size"] >= 1

        # Flush queue -> WAL fsync -> SQLite
        flush_res = flush_persistence_queue()
        assert flush_res["queue_depth"] == 0
        hist = get_sensor_history(test_id, db=db)
        assert len(hist["timestamps"]) >= 2

        # 5. Crash Simulation + WAL Replay Recovery (idempotent)
        crash_res = simulate_engine_crash(mode="wal_window")
        assert crash_res["ok"] is True
        crashed_state = get_engine_state()
        assert crashed_state["cache"]["size"] == 0, "RAM cache must be empty after crash"

        rec_res = simulate_wal_recovery()
        assert rec_res["status"] == "SUCCESS"
        assert rec_res["corrupted_blocks"] == 0
        assert rec_res["active_cache_entries_restored"] > 0

        recover_engine_from_wal()

        # 6. Storage Flow Demo, Hybrid Score Calc & KV Console compatibility
        calc_res = calculate_hybrid_score(HybridScoreCalcRequest(priority=9.2, frequency=50, recency=8.0, ttl=9.0))
        assert calc_res["score"] == 22.1
        demo_res = demonstrate_storage_flow(machine_id="PMP-101", db=db)
        assert demo_res["status"] == "SUCCESS" and len(demo_res["steps"]) == 5
        kv_res = execute_command(KVCommandRequest(command="PING"), db=db)
        assert kv_res["result"] == "PONG"

        # Cleanup test machine
        delete_machine(test_id, current_user=None, db=db)
    finally:
        db.close()
        hybrid_cache.stop_engine()


if __name__ == "__main__":
    print("Running EdgeVault E1/E2 DS & Database Verification...")
    test_e1_hashmap_chaining_and_rehash()
    print("  [PASS] E1 Custom HashMap (FNV-1a, separate chaining, 0.75 rehash)")
    test_e1_dll_mru_lru_and_priority_eviction()
    print("  [PASS] E1 DoublyLinkedList (MRU/LRU) & Priority-Aware Eviction")
    test_e1_ttl_expired_evicted_first()
    print("  [PASS] E1 TTL Expiration Prioritized Before Priority Eviction")
    test_e2_wal_crc32_and_corruption_detection()
    print("  [PASS] E2 Disk WAL (LSN|CRC32|payload, os.fsync, corruption detection)")
    test_e2_sqlite_wal_mode_and_crash_recovery()
    print("  [PASS] E2 SQLite WAL Mode, RAM-First Delay, Crash Recovery, KV & ML Preservation")
    print("ALL E1/E2 VERIFICATION TESTS PASSED!")

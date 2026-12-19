#!/usr/bin/env python3
"""Walkthrough script comparing primary RAM cache vs secondary SQLite + WAL storage."""

import json
import sys
import time
from datetime import datetime, timezone

from backend.cache import hybrid_cache
from backend.database import SessionLocal
from backend.ml_engine import ml_engine
from backend.models import Machine, MachineReading


def _section(title: str) -> None:
    print(f"\n--- {title} ---")


def _pause(msg: str, auto: bool) -> None:
    if auto:
        print(f"\n[auto] {msg}")
        time.sleep(0.5)
    else:
        input(f"\nPress Enter to {msg}... ")


def demonstrate_flow(auto: bool = False) -> None:
    db = SessionLocal()
    demo_key = "PMP-DEMO-99"

    try:
        _section("EdgeVault Cache vs Persistent Storage Walkthrough")
        print("Primary:   in-memory FNV-1a HashMap + segmented LRU lists")
        print("Secondary: SQLite (WAL mode) + CRC32 write-ahead log (os.fsync)")

        hybrid_cache.invalidate(demo_key)
        existing = db.query(Machine).filter(Machine.id == demo_key).first()
        if existing:
            db.query(MachineReading).filter(MachineReading.machine_id == demo_key).delete()
            db.delete(existing)
            db.commit()

        _section("1. Telemetry ingress (PUT)")
        telemetry = {
            "temperature": 84.5,
            "vibration": 4.1,
            "pressure": 185.0,
            "flow_rate": 11.2,
            "rpm": 1750,
            "operational_hours": 6200,
        }
        print(json.dumps(telemetry, indent=2))

        pred = ml_engine.predict(**telemetry)
        priority = pred["priority"]
        print(
            f"ML score: status={pred['predicted_status']} "
            f"hybrid={pred['hybrid_risk_score']} priority={priority}/10.0"
        )

        t0 = time.perf_counter()
        machine_rec = Machine(
            id=demo_key,
            name="Demo Feed Pump 99",
            type="Centrifugal Slurry Pump",
            line="Line A - Primary Intake",
            status=pred["predicted_status"],
            anomaly_score=pred["hybrid_risk_score"],
            priority=priority,
            operational_hours=telemetry["operational_hours"],
            storage="Both",
            issue_detected=pred["issue_detected"],
            recommendation=pred["recommendation"],
        )
        db.add(machine_rec)
        db.add(MachineReading(machine_id=demo_key, **telemetry, timestamp=datetime.now(timezone.utc)))
        db.commit()
        disk_write_ms = round((time.perf_counter() - t0) * 1000, 2)
        print(f"SQLite write: {disk_write_ms} ms")

        t0 = time.perf_counter()
        cache_payload = {
            "id": demo_key,
            "name": machine_rec.name,
            "status": machine_rec.status,
            "temp": telemetry["temperature"],
            "vibration": telemetry["vibration"],
            "pressure": telemetry["pressure"],
            "rpm": telemetry["rpm"],
            "flow_rate": telemetry["flow_rate"],
            "hours": telemetry["operational_hours"],
            "anomaly_score": machine_rec.anomaly_score,
            "priority": priority,
            "storage": "Both",
        }
        node = hybrid_cache.put(demo_key, cache_payload, priority=priority)
        ram_write_ms = round((time.perf_counter() - t0) * 1000, 2)
        bucket_idx = hybrid_cache._hash(demo_key)
        wal_id = hybrid_cache.wal_log[0]["id"] if hybrid_cache.wal_log else "n/a"
        print(f"RAM write: {ram_write_ms} ms (bucket {bucket_idx}/{hybrid_cache.table_size}, score={node.calculate_hybrid_score()}, wal={wal_id})")

        _pause("run a cache hit (GET)", auto)
        _section("2. Cache hit (RAM)")
        data, source, lat_ms = hybrid_cache.get(demo_key, db)
        print(f"source={source} latency={lat_ms} ms temp={data['temp']}C vib={data['vibration']}mm/s score={data.get('_hybrid_score')}")

        _pause("evict entry from RAM", auto)
        _section("3. Eviction from RAM")
        evicted = hybrid_cache.invalidate(demo_key)
        in_ram = any(n.key == demo_key for b in hybrid_cache.buckets for n in b)
        in_sqlite = db.query(Machine).filter(Machine.id == demo_key).first() is not None
        print(f"evicted={evicted} in_ram={in_ram} in_sqlite={in_sqlite}")

        _pause("run a cache miss (SQLite fallback + warm-up)", auto)
        _section("4. Cache miss and warm-up")
        _, source_miss, lat_miss = hybrid_cache.get(demo_key, db)
        print(f"source={source_miss} latency={lat_miss} ms (re-inserted into RAM)")

        _pause("verify subsequent cache hit", auto)
        _section("5. Subsequent read after warm-up")
        _, source_warm, lat_warm = hybrid_cache.get(demo_key, db)
        speedup = f"{round(lat_miss / lat_warm, 1)}x" if lat_warm > 0 else "n/a (<0.01 ms)"
        print(f"source={source_warm} latency={lat_warm} ms speedup={speedup}")

        _section("6. WAL recovery replay")
        recovery = hybrid_cache.replay_wal_recovery()
        print(json.dumps(recovery, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    demonstrate_flow(auto="--auto" in sys.argv)

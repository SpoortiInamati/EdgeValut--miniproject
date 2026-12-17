#!/usr/bin/env python3
"""
EdgeVault Warm GET Benchmark (scripts/bench_get.py)
Measures warm GET latency (p50, p95, p99) under defined concurrent load
(default: 50 machines, 10 readings/sec background writes, 8 concurrent GET clients)
and exits non-zero if p95 >= 10.0 ms.
"""
import argparse
import http.client
import json
import math
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import List


def percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def _http_json(conn: http.client.HTTPConnection, method: str, path: str, body: dict = None):
    headers = {"Connection": "keep-alive"}
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode("utf-8")
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    return resp.status, json.loads(raw.decode("utf-8")) if raw else {}


def run_benchmark(
    base_url: str,
    num_machines: int,
    write_rps: float,
    num_clients: int,
    duration_sec: float,
    p95_limit_ms: float,
) -> int:
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    # 1. Seed / verify `num_machines` machines and warm them in RAM cache
    setup_conn = http.client.HTTPConnection(host, port, timeout=10)
    status, existing = _http_json(setup_conn, "GET", "/api/machines")
    if status != 200 or not isinstance(existing, list):
        print(f"[BENCH] Failed to query /api/machines: HTTP {status}", file=sys.stderr)
        return 2

    machine_ids = [m["id"] for m in existing[:num_machines]]
    idx = 0
    while len(machine_ids) < num_machines:
        mid = f"BENCH-PMP-{idx:03d}"
        idx += 1
        if mid in machine_ids:
            continue
        st, _ = _http_json(setup_conn, "POST", "/api/machines", {
            "id": mid,
            "name": f"Benchmark Pump {idx}",
            "type": "Centrifugal Pump",
            "line": "Line B",
            "temperature": 71.5,
            "vibration": 1.9,
            "pressure": 152.0,
            "flow_rate": 10.5,
            "rpm": 1490,
            "operational_hours": 1000.0,
        })
        if st in (200, 400):
            machine_ids.append(mid)

    # Warm all target machines via GET so p50/p95 measure warm GET path
    for mid in machine_ids:
        st, _ = _http_json(setup_conn, "GET", f"/api/machines/{urllib.parse.quote(mid)}")
        if st != 200:
            print(f"[BENCH] Warmup GET failed for {mid}: HTTP {st}", file=sys.stderr)
            return 2
    setup_conn.close()

    # 2. Run concurrent GET load + defined write RPS for `duration_sec`
    stop_event = threading.Event()
    write_errors = 0
    write_count = 0

    def _writer_loop():
        nonlocal write_errors, write_count
        wconn = http.client.HTTPConnection(host, port, timeout=10)
        interval = (1.0 / write_rps) if write_rps > 0 else 1.0
        i = 0
        next_t = time.perf_counter()
        while not stop_event.is_set():
            if write_rps <= 0:
                stop_event.wait(0.1)
                continue
            now = time.perf_counter()
            if now < next_t:
                time.sleep(min(0.05, next_t - now))
                continue
            mid = machine_ids[i % len(machine_ids)]
            i += 1
            try:
                st, _ = _http_json(wconn, "POST", f"/api/machines/{urllib.parse.quote(mid)}/readings", {
                    "temperature": 72.0 + (i % 5) * 0.2,
                    "vibration": 2.0 + (i % 4) * 0.1,
                    "pressure": 152.0,
                    "flow_rate": 10.5,
                    "rpm": 1495,
                    "operational_hours": 1000.0 + i * 0.01,
                })
                if st == 200:
                    write_count += 1
                else:
                    write_errors += 1
            except Exception:
                write_errors += 1
                wconn.close()
                wconn = http.client.HTTPConnection(host, port, timeout=10)
            next_t += interval
        wconn.close()

    def _client_worker(client_idx: int):
        latencies_ms: List[float] = []
        errors = 0
        cconn = http.client.HTTPConnection(host, port, timeout=10)
        i = client_idx
        while not stop_event.is_set():
            mid = machine_ids[i % len(machine_ids)]
            i += 1
            path = f"/api/machines/{urllib.parse.quote(mid)}"
            t0 = time.perf_counter()
            try:
                st, _ = _http_json(cconn, "GET", path)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                if st == 200:
                    latencies_ms.append(dt_ms)
                else:
                    errors += 1
            except Exception:
                errors += 1
                cconn.close()
                cconn = http.client.HTTPConnection(host, port, timeout=10)
        cconn.close()
        return latencies_ms, errors

    writer = threading.Thread(target=_writer_loop, daemon=True)
    writer.start()

    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=num_clients) as pool:
        futs = [pool.submit(_client_worker, c) for c in range(num_clients)]
        time.sleep(duration_sec)
        stop_event.set()
        client_results = [f.result() for f in futs]
    elapsed = time.perf_counter() - t_start
    writer.join(timeout=2.0)

    all_latencies = sorted(lat for lats, _ in client_results for lat in lats)
    read_errors = sum(err for _, err in client_results)

    if not all_latencies:
        print("[BENCH] No successful GET requests recorded!", file=sys.stderr)
        return 2

    p50 = percentile(all_latencies, 50.0)
    p95 = percentile(all_latencies, 95.0)
    p99 = percentile(all_latencies, 99.0)
    rps_measured = len(all_latencies) / elapsed

    print("=" * 64)
    print("EdgeVault Warm GET Benchmark Results")
    print("=" * 64)
    print(f"Target URL      : {base_url}")
    print(f"Load Profile    : {len(machine_ids)} machines | {write_rps:.1f} writes/s | {num_clients} clients | {elapsed:.2f}s")
    print(f"GET Requests    : {len(all_latencies)} OK, {read_errors} errors ({rps_measured:.1f} req/s)")
    print(f"Write Readings  : {write_count} OK, {write_errors} errors")
    print(f"Warm GET p50    : {p50:.3f} ms")
    print(f"Warm GET p95    : {p95:.3f} ms  (limit < {p95_limit_ms:.1f} ms)")
    print(f"Warm GET p99    : {p99:.3f} ms")
    print("=" * 64)

    if read_errors > 0:
        print(f"FAIL: {read_errors} GET request errors occurred.", file=sys.stderr)
        return 1
    if p95 >= p95_limit_ms:
        print(f"FAIL: Warm GET p95 ({p95:.3f} ms) >= {p95_limit_ms:.1f} ms threshold.", file=sys.stderr)
        return 1

    print(f"PASS: Warm GET p95 ({p95:.3f} ms) < {p95_limit_ms:.1f} ms.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="EdgeVault Warm GET Benchmark")
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--machines", type=int, default=50)
    parser.add_argument("--rps", type=float, default=10.0, help="Background reading writes per second")
    parser.add_argument("--clients", type=int, default=8)
    parser.add_argument("--duration", type=float, default=4.0)
    parser.add_argument("--p95-limit-ms", type=float, default=10.0)
    args = parser.parse_args()

    sys.exit(run_benchmark(
        base_url=args.base_url,
        num_machines=args.machines,
        write_rps=args.rps,
        num_clients=args.clients,
        duration_sec=args.duration,
        p95_limit_ms=args.p95_limit_ms,
    ))


if __name__ == "__main__":
    main()

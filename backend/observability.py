"""Lightweight in-process request and cache metrics in Prometheus text format."""

import threading
import time
from collections import Counter
from typing import Dict


class MetricsRegistry:
    """Thread-safe counters and latency totals for the EdgeVault process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.requests_total: Dict[str, int] = Counter()
        self.errors_total: int = 0
        self.latency_ms_sum: float = 0.0
        self.latency_count: int = 0

    def record_request(self, status_code: int, duration_ms: float) -> None:
        bucket = f"{status_code // 100}xx"
        with self._lock:
            self.requests_total[bucket] += 1
            if status_code >= 500:
                self.errors_total += 1
            self.latency_ms_sum += max(0.0, duration_ms)
            self.latency_count += 1

    def render_prometheus(self, cache_stats: Dict[str, object] | None = None) -> str:
        with self._lock:
            uptime = max(0.0, time.time() - self.started_at)
            reqs = dict(self.requests_total)
            errors = self.errors_total
            lat_sum = self.latency_ms_sum
            lat_cnt = self.latency_count

        total_reqs = sum(reqs.values())
        avg_lat = (lat_sum / lat_cnt) if lat_cnt else 0.0

        lines = [
            "# HELP edgevault_uptime_seconds Process uptime in seconds.",
            "# TYPE edgevault_uptime_seconds gauge",
            f"edgevault_uptime_seconds {uptime:.2f}",
            "# HELP edgevault_requests_total Total HTTP requests handled.",
            "# TYPE edgevault_requests_total counter",
            f"edgevault_requests_total {total_reqs}",
        ]
        for bucket in sorted(reqs):
            lines.append(f'edgevault_requests_by_status_total{{class="{bucket}"}} {reqs[bucket]}')

        lines.extend([
            "# HELP edgevault_errors_total Total HTTP 5xx responses.",
            "# TYPE edgevault_errors_total counter",
            f"edgevault_errors_total {errors}",
            "# HELP edgevault_request_latency_ms_avg Average HTTP request latency in milliseconds.",
            "# TYPE edgevault_request_latency_ms_avg gauge",
            f"edgevault_request_latency_ms_avg {avg_lat:.3f}",
        ])

        if cache_stats:
            for metric_name, key in (
                ("edgevault_cache_entries", "current_entries"),
                ("edgevault_cache_hits_total", "hits"),
                ("edgevault_cache_misses_total", "misses"),
                ("edgevault_cache_evictions_total", "evictions"),
            ):
                val = cache_stats.get(key)
                if isinstance(val, (int, float)):
                    lines.extend([
                        f"# TYPE {metric_name} gauge",
                        f"{metric_name} {val}",
                    ])

        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()

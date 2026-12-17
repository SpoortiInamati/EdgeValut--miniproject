"""
EdgeVault E1 Data Structure Storage Engine & E2 Persistence Coordinator.
Implements:
- E1: Custom HashMap (FNV-1a 64-bit, Separate Chaining, 0.75 Load Factor Rehash)
- E1: Two Segmented Doubly Linked Lists (high_lru + normal_lru, O(1) tail eviction & 30% high cap demotion)
- E1: TTL Expiration, HIGH (90%) / LOW (80%) Watermarks waking reaper, hard capacity enforcement
- E2: Async Persistence Queue -> CRC32 Disk WAL (os.fsync, length/escaped framing) -> SQLite WAL Mode
- E2: Verified Snapshot Fallback, Checkpoint Backoff & Idempotent WAL Replay

=============================================================================
GLOBAL LOCK ACQUISITION ORDER (strictly ascending; never invert):
  1. registry_lock   (MachineRegistry._lock: admin machine create/delete & atomic snapshot swap)
  2. cache_lock      (HybridStorageCache._lock: exclusive RLock protecting HashMap + normal_lru/high_lru)
  3. touch_lock / queue_lock (HybridStorageCache._touch_lock / HybridStorageCache.queue_lock)
  4. wal.lock        (Wal.lock: edgevault.wal append / fsync / inspect / truncate)
  5. db_bridge.lock  (SqliteStorageBridge.lock: edgevault.db WAL commits & snapshots)

Note on GET locking:
  GET mutates LRU position (move_to_front) and frequency metadata, so ALL GET paths
  (`get`, `kv_get`) acquire the exclusive `cache_lock` with an explicit acquire timeout.
  No shared/reader lock is used for LRU reads.
=============================================================================
"""
import json
import time
import threading
from contextlib import contextmanager
from collections import deque
from datetime import datetime
from types import MappingProxyType
from typing import Dict, Any, Optional, List, Tuple

from sqlalchemy.orm import Session
from backend.config import settings
from backend.wal_persistence import (
    PState,
    PSTATE_ORDER,
    Wal,
    EventLog,
    SqliteStorageBridge,
    SHUTDOWN_MARKER_PAYLOAD,
    kv_encode,
    kv_decode,
    now_ms,
    wal_file,
    sqlite_bridge,
    event_log,
)

# Normalized internal eviction weights (convex combination summing strictly to 1.0)
# Preserves the exact 5 : 3 : 2 : 1 ratio from the EdgeVault specification.
_RAW_W_SUM = 0.5 + 0.3 + 0.2 + 0.1  # 1.1
W_P = round(0.5 / _RAW_W_SUM, 6)
W_F = round(0.3 / _RAW_W_SUM, 6)
W_R = round(0.2 / _RAW_W_SUM, 6)
W_T = round(1.0 - (W_P + W_F + W_R), 6)  # ensures exact sum == 1.0


class LockAcquireTimeoutError(RuntimeError):
    """Raised cleanly when lock acquisition exceeds its configured timeout."""


class CacheCapacityError(RuntimeError):
    """Raised cleanly when cache is at hard capacity and no committed node may be evicted."""


@contextmanager
def _acquire_lock(lock: Any, name: str, timeout: float = 5.0):
    acquired = lock.acquire(timeout=timeout)
    if not acquired:
        raise LockAcquireTimeoutError(f"Timeout waiting for '{name}' after {timeout:.2f}s")
    try:
        yield
    finally:
        lock.release()


def fnv1a_64(k: str) -> int:
    """Deterministic 64-bit FNV-1a hash function (matches C++ E1 HashMap)."""
    h = 1469598103934665603
    for b in k.encode("utf-8"):
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


class MachineRegistry:
    """
    Thread-safe immutable machine metadata registry.
    Reads are lock-free via atomic reference assignment to a MappingProxyType snapshot;
    admin mutations acquire registry_lock (Order #1) and commit to SQLite BEFORE swapping.
    """

    def __init__(self, lock_timeout_sec: float = 5.0):
        self._lock = threading.RLock()
        self.lock_timeout_sec = lock_timeout_sec
        self._registry: MappingProxyType = MappingProxyType({})

    def get(self, machine_id: str) -> Optional[MappingProxyType]:
        return self._registry.get(machine_id)

    def is_active(self, machine_id: str) -> bool:
        entry = self._registry.get(machine_id)
        return bool(entry and entry.get("active", 0) == 1)

    def snapshot(self) -> MappingProxyType:
        return self._registry

    def replace_all(self, entries: Dict[str, Dict[str, Any]]):
        with _acquire_lock(self._lock, "registry_lock", self.lock_timeout_sec):
            frozen = {k: MappingProxyType(dict(v)) for k, v in entries.items()}
            self._registry = MappingProxyType(frozen)

    def upsert(self, machine_id: str, meta: Dict[str, Any]):
        with _acquire_lock(self._lock, "registry_lock", self.lock_timeout_sec):
            new_map = dict(self._registry)
            new_map[machine_id] = MappingProxyType(dict(meta))
            self._registry = MappingProxyType(new_map)

    def deactivate(self, machine_id: str):
        with _acquire_lock(self._lock, "registry_lock", self.lock_timeout_sec):
            new_map = dict(self._registry)
            existing = dict(new_map.get(machine_id, {"id": machine_id}))
            existing["active"] = 0
            new_map[machine_id] = MappingProxyType(existing)
            self._registry = MappingProxyType(new_map)

    def remove(self, machine_id: str):
        with _acquire_lock(self._lock, "registry_lock", self.lock_timeout_sec):
            new_map = dict(self._registry)
            new_map.pop(machine_id, None)
            self._registry = MappingProxyType(new_map)


class CacheNode:
    """Combined E1 Node belonging simultaneously to HashMap chain and segmented DoublyLinkedList."""

    def __init__(
        self,
        key: str,
        value: Dict[str, Any],
        priority: float = 5.0,
        ttl_minutes: int = 60,
        record_id: str = "",
        seq: int = 0,
        expires_ts_override: Optional[int] = None,
        requires_wal: bool = True,
    ):
        now_sec = time.time()
        now_m = int(now_sec * 1000)

        self.key: str = key
        self.value: Dict[str, Any] = value
        self.priority: float = float(priority)  # 0.0 to 10.0
        self.frequency: int = 1
        self.created_at: float = now_sec
        self.last_access: float = now_sec
        self.ttl_seconds: int = max(1, int(ttl_minutes * 60))

        if expires_ts_override is not None:
            self.expires_ts: int = int(expires_ts_override)
            self.expires_at: float = self.expires_ts / 1000.0
        else:
            self.expires_at: float = now_sec + self.ttl_seconds
            self.expires_ts: int = now_m + self.ttl_seconds * 1000

        # Millisecond timestamps & lifecycle state (E1/E2 parity)
        self.insert_ts: int = now_m
        self.last_access_ts: int = now_m
        self.record_id: str = record_id or f"{key}-{now_m}"
        self.seq: int = seq
        self.state: str = PState.RAM_STORED
        self.checkpointed: bool = False
        self.requires_wal: bool = requires_wal
        self.tier: str = "normal"  # "high" or "normal"
        self.eviction_priority: float = _clamp01(self.priority / 10.0) * W_P

        # Data structure intrusive pointers
        self.prev: Optional["CacheNode"] = None  # toward MRU (HEAD)
        self.next: Optional["CacheNode"] = None  # toward LRU (TAIL)
        self.chain: Optional["CacheNode"] = None  # separate chaining in HashMap bucket
        self.hash: int = fnv1a_64(key)

    @property
    def access_count(self) -> int:
        return self.frequency

    @access_count.setter
    def access_count(self, val: int):
        self.frequency = val

    def is_expired(self, now_sec: Optional[float] = None) -> bool:
        t = now_sec if now_sec is not None else time.time()
        return t > self.expires_at

    def get_recency_score(self) -> float:
        """Returns 0.0 to 10.0 based on minutes since last access."""
        elapsed_mins = (time.time() - self.last_access) / 60.0
        return max(0.0, min(10.0, 10.0 - elapsed_mins))

    def get_ttl_factor(self) -> float:
        """Returns 0.0 to 10.0 based on remaining TTL proportion."""
        remaining_secs = max(0.0, self.expires_at - time.time())
        ratio = remaining_secs / self.ttl_seconds if self.ttl_seconds > 0 else 0.0
        return round(ratio * 10.0, 2)

    def calculate_hybrid_score(self) -> float:
        """
        Display score matching frontend slider formula (weights normalized by 1.1 sum -> convex 1.0 in eviction_priority,
        while UI display preserves 0.5P + 0.3F + 0.2R + 0.1T specification):
        Score = 0.5 * Priority + 0.3 * Frequency + 0.2 * Recency + 0.1 * TTL
        """
        p = self.priority
        f = min(100, self.frequency)
        r = self.get_recency_score()
        t = self.get_ttl_factor()
        score = 0.5 * p + 0.3 * f + 0.2 * r + 0.1 * t
        return round(score, 2)

    def to_dict(self) -> Dict[str, Any]:
        rem_ms = max(0, int((self.expires_at - time.time()) * 1000))
        return {
            "key": self.key,
            "record_id": self.record_id,
            "state": self.state,
            "checkpointed": self.checkpointed,
            "tier": self.tier,
            "priority": self.priority,
            "eviction_priority": round(self.eviction_priority, 4),
            "frequency": self.frequency,
            "access_count": self.frequency,
            "recency_score": round(self.get_recency_score(), 1),
            "ttl_remaining_mins": max(0, int(rem_ms / 60000)),
            "ttl_remaining_ms": rem_ms,
            "expires_ts": self.expires_ts,
            "hybrid_score": self.calculate_hybrid_score(),
            "created_at": datetime.fromtimestamp(self.created_at).strftime("%Y-%m-%d %H:%M:%S"),
            "last_access": datetime.fromtimestamp(self.last_access).strftime("%Y-%m-%d %H:%M:%S"),
        }


class DoublyLinkedList:
    """Custom Doubly Linked List: HEAD = Most Recently Used (MRU), TAIL = Least Recently Used (LRU)."""

    def __init__(self):
        self._head: Optional[CacheNode] = None
        self._tail: Optional[CacheNode] = None
        self._size: int = 0

    def head(self) -> Optional[CacheNode]:
        return self._head

    def tail(self) -> Optional[CacheNode]:
        return self._tail

    def size(self) -> int:
        return self._size

    def push_front(self, node: CacheNode):
        node.prev = None
        node.next = self._head
        if self._head:
            self._head.prev = node
        self._head = node
        if not self._tail:
            self._tail = node
        self._size += 1

    def remove(self, node: CacheNode):
        if node.prev:
            node.prev.next = node.next
        else:
            self._head = node.next
        if node.next:
            node.next.prev = node.prev
        else:
            self._tail = node.prev
        node.prev = None
        node.next = None
        self._size -= 1

    def move_to_front(self, node: CacheNode):
        if node is self._head:
            return
        self.remove(node)
        self.push_front(node)

    def to_list(self) -> List[CacheNode]:
        cur = self._head
        res: List[CacheNode] = []
        while cur:
            res.append(cur)
            cur = cur.next
        return res

    def clear(self):
        cur = self._head
        while cur:
            nx = cur.next
            cur.prev = None
            cur.next = None
            cur = nx
        self._head = None
        self._tail = None
        self._size = 0


class _CombinedLRUView:
    """Read-only compatibility facade across high_lru + normal_lru."""

    def __init__(self, high_lru: DoublyLinkedList, normal_lru: DoublyLinkedList):
        self._high = high_lru
        self._normal = normal_lru

    def head(self) -> Optional[CacheNode]:
        return self._high.head() or self._normal.head()

    def tail(self) -> Optional[CacheNode]:
        return self._normal.tail() or self._high.tail()

    def size(self) -> int:
        return self._high.size() + self._normal.size()

    def to_list(self) -> List[CacheNode]:
        return self._high.to_list() + self._normal.to_list()


class HashMap:
    """
    Custom Separate-Chaining HashMap using FNV-1a 64-bit hashing.
    Power-of-2 bucket sizing with dynamic rehashing at load factor 0.75.
    """

    def __init__(self, init_buckets: int = 64):
        n = 8
        while n < init_buckets:
            n <<= 1
        self._buckets: List[Optional[CacheNode]] = [None] * n
        self._size: int = 0

    def size(self) -> int:
        return self._size

    def bucket_count(self) -> int:
        return len(self._buckets)

    def hash_key(self, k: str) -> int:
        return fnv1a_64(k)

    def bucket_of(self, k: str) -> int:
        return self.hash_key(k) & (len(self._buckets) - 1)

    def insert(self, node: CacheNode):
        if (self._size + 1) * 4 > len(self._buckets) * 3:
            self._rehash(len(self._buckets) * 2)
        node.hash = self.hash_key(node.key)
        b = node.hash & (len(self._buckets) - 1)
        node.chain = self._buckets[b]
        self._buckets[b] = node
        self._size += 1

    def find(self, key: str) -> Optional[CacheNode]:
        h = self.hash_key(key)
        cur = self._buckets[h & (len(self._buckets) - 1)]
        while cur:
            if cur.hash == h and cur.key == key:
                return cur
            cur = cur.chain
        return None

    def erase(self, key: str) -> Optional[CacheNode]:
        h = self.hash_key(key)
        b = h & (len(self._buckets) - 1)
        prev: Optional[CacheNode] = None
        cur = self._buckets[b]
        while cur:
            if cur.hash == h and cur.key == key:
                if prev:
                    prev.chain = cur.chain
                else:
                    self._buckets[b] = cur.chain
                cur.chain = None
                self._size -= 1
                return cur
            prev = cur
            cur = cur.chain
        return None

    def clear(self):
        for head in self._buckets:
            cur = head
            while cur:
                nx = cur.chain
                cur.chain = None
                cur = nx
        self._buckets = [None] * len(self._buckets)
        self._size = 0

    def _rehash(self, new_bucket_count: int):
        old = self._buckets
        self._buckets = [None] * new_bucket_count
        for head in old:
            cur = head
            while cur:
                nx = cur.chain
                b = cur.hash & (new_bucket_count - 1)
                cur.chain = self._buckets[b]
                self._buckets[b] = cur
                cur = nx


class HybridStorageCache:
    """
    EdgeVault Hybrid Storage Cache Engine & Persistence Coordinator:
    - E1: HashMap (FNV-1a + Separate Chaining + 0.75 Rehash) + Two LRU Lists (high_lru / normal_lru) + TTL
    - E1: O(1) Tail Eviction + 30% High-Priority Cap + 90%/80% Reaper Watermarks
    - E2: Persistence Queue -> Disk WAL (CRC32 + os.fsync) -> SQLite WAL Mode
    - E2: Snapshot Verification, Checkpoint Failure Backoff & Idempotent WAL Replay
    """

    def __init__(
        self,
        table_size: int = 64,
        max_entries: int = 150,
        ttl_ms: int = 3600000,
        wal: Optional[Wal] = None,
        db_bridge: Optional[SqliteStorageBridge] = None,
        events: Optional[EventLog] = None,
        registry: Optional[MachineRegistry] = None,
        high_priority_threshold: float = 6.5,
        lock_timeout_sec: float = 5.0,
    ):
        self.max_entries: int = max(1, int(max_entries))
        self.ttl_ms: int = ttl_ms
        self.high_priority_threshold: float = high_priority_threshold
        self.lock_timeout_sec: float = lock_timeout_sec

        self.hash_map: HashMap = HashMap(table_size)
        self.high_lru: DoublyLinkedList = DoublyLinkedList()
        self.normal_lru: DoublyLinkedList = DoublyLinkedList()
        self.dll: _CombinedLRUView = _CombinedLRUView(self.high_lru, self.normal_lru)

        self._lock = threading.RLock()  # cache_lock (Order #2)
        self._touch_lock = threading.Lock()  # touch_lock (Order #3)
        self._touches: List[Tuple[str, int]] = []

        # Telemetry & Performance Metrics (real measured values)
        self.hit_count: int = 0
        self.miss_count: int = 0
        self.eviction_count: int = 0
        self.demotion_count: int = 0
        self.expired_count: int = 0
        self.put_count: int = 0
        self.delete_count: int = 0
        self.duplicates_skipped: int = 0
        self.out_of_order_skipped: int = 0
        self.total_cache_latency_ms: float = 0.0
        self.total_sqlite_latency_ms: float = 0.0
        self._start_epoch: float = time.time()
        self.seq: int = 0
        self.boot_ms: int = now_ms()
        self.eviction_history: deque = deque(maxlen=50)

        # E2 Persistence & Registry Engine bindings
        self.wal: Wal = wal if wal is not None else wal_file
        self.db_bridge: SqliteStorageBridge = db_bridge if db_bridge is not None else sqlite_bridge
        self.events: EventLog = events if events is not None else event_log
        self.registry: MachineRegistry = registry if registry is not None else MachineRegistry()

        # Persistence Queue & Worker Control
        self.queue: deque = deque()
        self.queue_lock = threading.Lock()  # Order #3
        self.queue_paused: bool = False
        self.queue_closed: bool = False
        self.hold_sqlite: bool = False
        self.unapplied_wal: deque = deque()  # items: (lsn, it, attempts, next_retry_ms)
        self.worker_busy: bool = False
        self.delay_until: int = 0
        self.storage_delay_ms: int = 5000
        self.persist_delay_ms: int = 0

        # Checkpoint failure backoff & WAL truncation guard (Req 3)
        self.max_checkpoint_failures: int = settings.MAX_CHECKPOINT_FAILURES
        self.consecutive_checkpoint_failures: int = 0
        self.wal_truncation_blocked: bool = False
        self.checkpoint_backoff_base_ms: int = 25
        self.checkpoint_backoff_max_ms: int = 2000
        self.checkpoint_alerts: deque = deque(maxlen=50)

        self.state: str = "STOPPED"
        self.abort_flag: bool = False
        self._reaper_wake_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._reaper_thread: Optional[threading.Thread] = None

        # Live WAL log feed cache
        self._recent_wal_feed: deque = deque(maxlen=25)
        self.last_recovery: Optional[Dict[str, Any]] = None
        self.last_crash: Optional[Dict[str, Any]] = None

    @property
    def high_cap(self) -> int:
        return max(1, int(self.max_entries * 0.30))

    @property
    def high_watermark(self) -> int:
        return max(1, int(self.max_entries * 0.90))

    @property
    def low_watermark(self) -> int:
        return max(1, int(self.max_entries * 0.80))

    def _list_for_tier(self, tier: str) -> DoublyLinkedList:
        return self.high_lru if tier == "high" else self.normal_lru

    # ------------------------------------------------------------------
    # Legacy compatibility properties for scripts/routers
    # ------------------------------------------------------------------
    @property
    def table_size(self) -> int:
        return self.hash_map.bucket_count()

    @property
    def buckets(self) -> List[List[CacheNode]]:
        """Read-only bucket chains view preserving compatibility with legacy inspection callers."""
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            out: List[List[CacheNode]] = []
            for head in self.hash_map._buckets:
                chain_list: List[CacheNode] = []
                cur = head
                while cur:
                    chain_list.append(cur)
                    cur = cur.chain
                out.append(chain_list)
            return out

    @property
    def wal_log(self) -> List[Dict[str, Any]]:
        if self._recent_wal_feed:
            return list(self._recent_wal_feed)
        db_rows = self.db_bridge.recent_wal_rows(limit=25)
        if db_rows:
            return db_rows
        return []

    def _hash(self, key: str) -> int:
        return self.hash_map.bucket_of(key)

    def count(self) -> int:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            return self.high_lru.size() + self.normal_lru.size()

    def get_all_nodes(self) -> List[CacheNode]:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            self._drain_touches_locked(now_m)
            nodes = self.high_lru.to_list() + self.normal_lru.to_list()
            for idx, n in enumerate(nodes):
                self._update_node_priority_locked(n, now_m, idx, len(nodes))
            return nodes

    def peek_node(self, key: str) -> Optional[CacheNode]:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            return self.hash_map.find(key)

    # ------------------------------------------------------------------
    # Lifecycle: Start / Stop / Background Persistence Worker & Reaper
    # ------------------------------------------------------------------
    def _verified_truncate_wal(self, ckpt_lsn: int) -> bool:
        """Runs PRAGMA integrity_check and creates a verified rolling snapshot before truncating WAL."""
        if self.wal_truncation_blocked or ckpt_lsn <= 0:
            return False
        snap_res = self.db_bridge.create_verified_snapshot()
        if not snap_res.get("ok"):
            self.events.add(
                "WAL_TRUNCATE_SKIPPED",
                f"integrity/snapshot check failed: {snap_res.get('error')}",
                "error",
            )
            return False
        return self.wal.truncate_through(int(snap_res.get("checkpoint_lsn", ckpt_lsn)))

    def start_engine(self) -> Dict[str, Any]:
        if self.state == "RUNNING":
            return {"ok": True, "already_running": True}
        self.abort_flag = False
        self.hold_sqlite = False
        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            self.queue_closed = False
            self.queue_paused = False

        # Verify SQLite integrity or fall back to newest/previous verified snapshot (Req 2)
        fb = self.db_bridge.verify_or_fallback_startup()
        if fb.get("fallback_used"):
            self.events.add(
                "SNAPSHOT_FALLBACK",
                f"Restored primary DB from {fb.get('source')} snapshot (snapshot_lsn={fb.get('snapshot_lsn')}, newest_failed={fb.get('newest_failed')})",
                "warn",
            )

        self.db_bridge.open()
        self.wal.open()

        # Perform automatic WAL inspection + replay recovery on boot
        rep = self.replay_wal_recovery()

        # Seed WAL display feed from SQLite wal_log
        for row in reversed(self.db_bridge.recent_wal_rows(limit=25)):
            self._recent_wal_feed.appendleft(row)

        self.state = "RUNNING"
        self._reaper_wake_event.clear()
        if not self._worker_thread or not self._worker_thread.is_alive():
            self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
            self._worker_thread.start()
        if not self._reaper_thread or not self._reaper_thread.is_alive():
            self._reaper_thread = threading.Thread(target=self._reaper_loop, daemon=True)
            self._reaper_thread.start()

        return {"ok": True, "recovery": rep, "snapshot_startup": fb}

    def stop_engine(self) -> Dict[str, Any]:
        if self.state != "RUNNING":
            return {"ok": False, "error": "Engine is not running"}
        self.delay_until = 0
        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            pending = len(self.queue)
            self.queue_closed = True
            self.queue_paused = False
        self.hold_sqlite = False

        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=5.0)

        ckpt = self.db_bridge.checkpoint_lsn()
        self._verified_truncate_wal(ckpt)

        # Write clean-shutdown marker before closing WAL (Req 1)
        if self.wal.is_open():
            self.wal.append_shutdown_marker()
            self.wal.sync()

        self.abort_flag = True
        self._reaper_wake_event.set()
        if self._reaper_thread and self._reaper_thread.is_alive():
            self._reaper_thread.join(timeout=1.0)

        self.db_bridge.log_events(self.events.take_unsaved())
        self.db_bridge.close()
        self.wal.close()
        self.state = "STOPPED"
        return {"ok": True, "drained_items": pending}

    def _ensure_running(self):
        if self.state != "RUNNING":
            self.start_engine()

    def _reaper_loop(self):
        while not self.abort_flag and self.state == "RUNNING":
            self._reaper_wake_event.wait(timeout=1.0)
            self._reaper_wake_event.clear()
            if self.abort_flag or self.state != "RUNNING":
                break
            expired = self.reap_expired()
            for x in expired:
                self.events.add(
                    "CACHE_TTL_EXPIRED",
                    f"{x['key']} rid={x['record_id']} state={x['state']}",
                    "warn",
                )
            self.evict_down_to_low_watermark()

    def _worker_loop(self):
        last_flush = now_ms()
        while not self.abort_flag:
            # 1. Process pending retries / unapplied WAL entries whose backoff timer has elapsed
            if not self.hold_sqlite and self.unapplied_wal:
                now_m = now_ms()
                head_lsn, head_it, attempts, next_retry_ms = self.unapplied_wal[0]
                if now_m >= next_retry_ms:
                    self.unapplied_wal.popleft()
                    self.worker_busy = True
                    ok = self._apply_sqlite(head_lsn, head_it, attempts=attempts)
                    if not ok and not self.abort_flag:
                        backoff = min(
                            self.checkpoint_backoff_max_ms,
                            int(self.checkpoint_backoff_base_ms * (2 ** min(attempts, 6))),
                        )
                        self.unapplied_wal.appendleft((head_lsn, head_it, attempts + 1, now_ms() + backoff))
                        time.sleep(min(0.05, backoff / 1000.0))
                    self.worker_busy = False
                    continue

            with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
                q_len = len(self.queue)
                paused = self.queue_paused
                closed = self.queue_closed

            if closed and q_len == 0 and not self.unapplied_wal:
                break

            if paused or q_len == 0:
                time.sleep(0.01)
                if now_ms() - last_flush > 500:
                    unsaved = self.events.take_unsaved()
                    if unsaved and self.db_bridge.is_open():
                        self.db_bridge.log_events(unsaved)
                    last_flush = now_ms()
                continue

            with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
                if not self.queue or self.queue_paused:
                    continue
                it = self.queue.popleft()

            self.worker_busy = True
            if self.persist_delay_ms > 0:
                time.sleep(self.persist_delay_ms / 1000.0)

            lsn = self.wal.append(it["payload"])
            if not lsn:
                self.events.add("WAL_APPEND_FAILED", f"rid={it['record_id']}", "error")
                self._notify_item_done(it)
                self.worker_busy = False
                continue

            self.events.add("WAL_APPEND", f"lsn={lsn} rid={it['record_id']} (buffered)")
            self.wal.sync()
            if self.wal.verify(lsn):
                self.events.add(
                    "WAL_FSYNC_SUCCESS",
                    f"lsn={lsn} rid={it['record_id']} CRC32 verified, fsync OK -> durable",
                )
            else:
                self.events.add("WAL_CRC_MISMATCH", f"lsn={lsn} verify failed", "error")

            self.mark_state(it["key"], it["record_id"], PState.WAL_COMMITTED)

            if self.hold_sqlite:
                self.unapplied_wal.append((lsn, it, 0, now_ms()))
                self.events.add(
                    "SQLITE_APPLY_HELD",
                    f"lsn={lsn} key={it['key']} held in WAL only (crash-window mode)",
                    "warn",
                )
                self._notify_item_done(it)
                self.worker_busy = False
                continue

            ok = self._apply_sqlite(lsn, it, attempts=0)
            if not ok and not self.abort_flag:
                backoff = min(self.checkpoint_backoff_max_ms, self.checkpoint_backoff_base_ms)
                self.unapplied_wal.append((lsn, it, 1, now_ms() + backoff))
            self._notify_item_done(it)
            self.worker_busy = False

        if self.db_bridge.is_open():
            self.db_bridge.log_events(self.events.take_unsaved())

    def _notify_item_done(self, it: Dict[str, Any]):
        ev = it.get("done_event")
        if ev is not None:
            ev.set()

    def _apply_sqlite(self, lsn: int, it: Dict[str, Any], attempts: int = 0) -> bool:
        """
        Idempotently commits a WAL entry to SQLite.
        On SQLite failure (Req 3): does NOT write a new WAL entry, does NOT roll back RAM,
        leaves node WAL_COMMITTED (checkpointed=False), records system_event + alert,
        and blocks WAL truncation after N consecutive failures.
        """
        import zlib

        t0 = time.perf_counter()
        raw_bytes = it["payload"].encode("utf-8")
        escaped = self.wal._escape_payload(it["payload"])
        encoded_field = f"len={len(raw_bytes)}:{escaped}"
        body = f"{lsn}|{encoded_field}".encode("utf-8")
        crc_hex = f"{(zlib.crc32(body) & 0xFFFFFFFF):08x}"

        res = self.db_bridge.apply(lsn, crc_hex, it["payload"])
        elapsed_ms = round(max(0.01, (time.perf_counter() - t0) * 1000), 2)
        if res >= 0:
            self.db_bridge.set_checkpoint(lsn)
            self.consecutive_checkpoint_failures = 0
            # Clear checkpoint truncation block once SQLite catches up (unless midlog corruption active)
            if not self.wal_truncation_blocked or (self.last_recovery is None or not self.last_recovery.get("midlog_corruption")):
                self.wal_truncation_blocked = False
            self.events.add("SQLITE_COMMIT", f"lsn={lsn} type={it['type']} rid={it['record_id']}")
            if res == 0:
                self.duplicates_skipped += 1
                self.events.add(
                    "DUPLICATE_SKIPPED",
                    f"rid={it['record_id']} already committed (idempotent)",
                    "warn",
                )
            self.mark_state(it["key"], it["record_id"], PState.PERSISTED, checkpointed=True)
            self._push_wal_feed(f"WAL-{lsn}", it.get("feed_op", "PUT"), it["key"], "COMMITTED", f"{elapsed_ms}ms", lsn=lsn, crc32=crc_hex)
            return True

        # Checkpoint failed: leave RAM WAL_COMMITTED (checkpointed=False), raise event & alert, schedule backoff retry
        self.consecutive_checkpoint_failures += 1
        fail_msg = (
            f"SQLite checkpoint failed for lsn={lsn} key={it['key']} attempt={attempts + 1} "
            f"(consecutive_failures={self.consecutive_checkpoint_failures}/{self.max_checkpoint_failures})"
        )
        self.events.add("CHECKPOINT_FAILED", fail_msg, "error")
        self.checkpoint_alerts.append(
            {"ts": now_ms(), "lsn": lsn, "key": it["key"], "failures": self.consecutive_checkpoint_failures, "message": fail_msg}
        )
        if self.db_bridge.is_open():
            self.db_bridge.record_checkpoint_alert(it["key"], fail_msg, severity="Critical")

        if self.consecutive_checkpoint_failures >= self.max_checkpoint_failures:
            self.wal_truncation_blocked = True
            self.events.add(
                "WAL_TRUNCATION_BLOCKED",
                f"Blocked WAL truncation after {self.consecutive_checkpoint_failures} consecutive checkpoint failures",
                "error",
            )
        return False

    def _enqueue_persistence(
        self,
        op_type: str,
        key: str,
        record_id: str,
        payload: str,
        wait_sync: bool = True,
        feed_op: str = "PUT",
    ):
        self._ensure_running()
        done_ev = threading.Event() if (wait_sync and not self.queue_paused and not self.hold_sqlite) else None
        item = {
            "type": op_type,
            "key": key,
            "record_id": record_id,
            "payload": payload,
            "done_event": done_ev,
            "feed_op": feed_op,
        }
        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            if not self.queue_closed:
                self.queue.append(item)
                q_depth = len(self.queue)
            else:
                q_depth = 0
        self.mark_state(key, record_id, PState.PENDING_PERSISTENCE, checkpointed=False)
        self.events.add(
            "PERSISTENCE_QUEUED",
            f"{key} rid={record_id} state=PENDING_PERSISTENCE queue_depth={q_depth}",
        )
        if done_ev is not None:
            done_ev.wait(timeout=2.0)

    # ------------------------------------------------------------------
    # E1 Core Cache Operations: O(1) Two-LRU Management, Watermarks & Eviction
    # ------------------------------------------------------------------
    def _drain_touches_locked(self, now_m: int):
        with _acquire_lock(self._touch_lock, "touch_lock", self.lock_timeout_sec):
            t = self._touches
            self._touches = []
        for k, ts in t:
            n = self.hash_map.find(k)
            if n:
                n.frequency += 1
                n.last_access_ts = ts
                n.last_access = ts / 1000.0
                self._list_for_tier(n.tier).move_to_front(n)

    def _update_node_priority_locked(self, n: CacheNode, now_m: int, idx: int = 0, total: int = 1):
        max_freq = max(1, n.frequency)
        P = _clamp01(n.priority / 10.0)
        F = _clamp01(n.frequency / max(10, max_freq))
        R = _clamp01(1.0 - idx / (total - 1)) if total > 1 else 1.0
        T = _clamp01((n.expires_ts - now_m) / max(1, n.ttl_seconds * 1000))
        n.eviction_priority = round(W_P * P + W_F * F + W_R * R + W_T * T, 6)

    def _is_evictable_locked(self, node: CacheNode) -> bool:
        """Never evict a node whose WAL-backed record is not yet WAL_COMMITTED (Req 5)."""
        if node.requires_wal and PSTATE_ORDER.get(node.state, 0) < PSTATE_ORDER[PState.WAL_COMMITTED]:
            return False
        return True

    def _pick_tail_victim_from_list(self, dll: DoublyLinkedList, now_m: int) -> Optional[Tuple[CacheNode, str, float]]:
        """O(1) amortized tail selection: takes the LRU tail directly if WAL-safe."""
        cur = dll.tail()
        while cur:
            if self._is_evictable_locked(cur):
                reason = "TTL_EXPIRED" if cur.expires_ts <= now_m else "LRU_TAIL_O1"
                return cur, reason, cur.eviction_priority
            cur = cur.prev
        return None

    def _select_victim_locked(self, now_m: int) -> Tuple[Optional[CacheNode], str, float]:
        """
        O(1) Segmented Two-LRU Victim Selection (Req 6):
        1. Prefer expired tails in normal_lru or high_lru.
        2. Otherwise take normal_lru.tail() in O(1); fall back to high_lru.tail() only if normal_lru has no evictable node.
        Never selects a node that is not yet WAL_COMMITTED.
        """
        n_tail = self.normal_lru.tail()
        if n_tail and n_tail.expires_ts <= now_m and self._is_evictable_locked(n_tail):
            return n_tail, "TTL_EXPIRED", n_tail.eviction_priority
        h_tail = self.high_lru.tail()
        if h_tail and h_tail.expires_ts <= now_m and self._is_evictable_locked(h_tail):
            return h_tail, "TTL_EXPIRED", h_tail.eviction_priority

        pick = self._pick_tail_victim_from_list(self.normal_lru, now_m)
        if pick:
            return pick
        pick = self._pick_tail_victim_from_list(self.high_lru, now_m)
        if pick:
            return pick
        return None, "", 0.0

    def _evict_node_locked(self, victim: CacheNode, reason: str, score: float, now_m: int) -> Dict[str, Any]:
        ev_rec = {
            "ts": now_m,
            "key": victim.key,
            "record_id": victim.record_id,
            "reason": reason,
            "score": score,
            "state": victim.state,
            "tier": victim.tier,
        }
        self._list_for_tier(victim.tier).remove(victim)
        self.hash_map.erase(victim.key)
        if reason == "TTL_EXPIRED":
            self.expired_count += 1
        else:
            self.eviction_count += 1
        self.eviction_history.append(ev_rec)
        self.events.add(
            "CACHE_EVICTION",
            f"{victim.key} tier={victim.tier} reason={reason} priority={score:.4f} was {victim.state}",
            "warn",
        )
        self._push_wal_feed("EVICT", "EVICT", victim.key, f"SCORE_{victim.calculate_hybrid_score()}", "0.05ms")
        return ev_rec

    def _enforce_high_cap_locked(self):
        """Caps high_lru at ~30% of max_entries, demoting oldest high-tail entries into normal_lru in O(1)."""
        cap = self.high_cap
        while self.high_lru.size() > cap:
            oldest_high = self.high_lru.tail()
            if not oldest_high:
                break
            self.high_lru.remove(oldest_high)
            oldest_high.tier = "normal"
            self.normal_lru.push_front(oldest_high)
            self.demotion_count += 1
            self.events.add(
                "HIGH_LRU_DEMOTION",
                f"{oldest_high.key} demoted from high_lru (cap={cap}) to normal_lru",
            )

    def mark_state(self, key: str, record_id: str, new_state: str, checkpointed: Optional[bool] = None) -> bool:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            n = self.hash_map.find(key)
            if not n:
                return False
            if record_id and n.record_id != record_id:
                return False
            if PSTATE_ORDER.get(new_state, 0) > PSTATE_ORDER.get(n.state, 0):
                n.state = new_state
            if checkpointed is not None:
                n.checkpointed = checkpointed
            return True

    def reap_expired(self) -> List[Dict[str, Any]]:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            out: List[Dict[str, Any]] = []
            for dll in (self.normal_lru, self.high_lru):
                for n in dll.to_list():
                    if n.expires_ts <= now_m and self._is_evictable_locked(n):
                        out.append(self._evict_node_locked(n, "TTL_EXPIRED", 0.0, now_m))
            return out

    def evict_down_to_low_watermark(self) -> int:
        """When cache occupancy reaches HIGH watermark (90%), evict committed LRU tails down to LOW watermark (80%)."""
        evicted = 0
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            total = self.high_lru.size() + self.normal_lru.size()
            if total < self.high_watermark:
                return 0
            while (self.high_lru.size() + self.normal_lru.size()) > self.low_watermark:
                victim, reason, score = self._select_victim_locked(now_m)
                if not victim:
                    break
                self._evict_node_locked(victim, f"WATERMARK_{reason}", score, now_m)
                evicted += 1
        return evicted

    # ------------------------------------------------------------------
    # Public E1 + E2 API (Backward-Compatible Signatures)
    # ------------------------------------------------------------------
    def _put_in_ram_locked(
        self,
        key: str,
        value: Dict[str, Any],
        priority: float = 5.0,
        ttl_minutes: int = 60,
        record_id: str = "",
        initial_state: str = PState.RAM_STORED,
        expires_ts_override: Optional[int] = None,
        requires_wal: bool = True,
        checkpointed: bool = False,
    ) -> Tuple[CacheNode, bool, List[Dict[str, Any]]]:
        now_m = now_ms()
        now_sec = now_m / 1000.0
        self._drain_touches_locked(now_m)
        self.put_count += 1
        self.seq += 1

        target_tier = "high" if float(priority) >= self.high_priority_threshold else "normal"
        existing = self.hash_map.find(key)
        if existing is not None:
            old_tier = existing.tier
            existing.value = value
            existing.priority = float(priority)
            existing.frequency += 1
            existing.last_access = now_sec
            existing.last_access_ts = now_m
            existing.ttl_seconds = max(1, int(ttl_minutes * 60))
            if expires_ts_override is not None:
                existing.expires_ts = int(expires_ts_override)
                existing.expires_at = existing.expires_ts / 1000.0
            else:
                existing.expires_at = now_sec + existing.ttl_seconds
                existing.expires_ts = now_m + existing.ttl_seconds * 1000
            if record_id:
                existing.record_id = record_id
            existing.seq = self.seq
            existing.state = initial_state
            existing.checkpointed = checkpointed
            existing.requires_wal = requires_wal
            self._list_for_tier(old_tier).remove(existing)
            existing.tier = target_tier
            self._list_for_tier(target_tier).push_front(existing)
            self._enforce_high_cap_locked()
            self._update_node_priority_locked(existing, now_m)
            return existing, False, []

        evicted_list: List[Dict[str, Any]] = []
        while (self.high_lru.size() + self.normal_lru.size()) >= max(1, self.max_entries):
            victim, reason, score = self._select_victim_locked(now_m)
            if not victim:
                raise CacheCapacityError(
                    f"Cache at hard capacity ({self.max_entries}) and all entries are pending WAL_COMMITTED"
                )
            evicted_list.append(self._evict_node_locked(victim, reason, score, now_m))

        node = CacheNode(
            key=key,
            value=value,
            priority=priority,
            ttl_minutes=ttl_minutes,
            record_id=record_id or f"{key}-{self.boot_ms}-{self.seq}",
            seq=self.seq,
            expires_ts_override=expires_ts_override,
            requires_wal=requires_wal,
        )
        node.state = initial_state
        node.checkpointed = checkpointed
        node.tier = target_tier
        self.hash_map.insert(node)
        self._list_for_tier(target_tier).push_front(node)
        self._enforce_high_cap_locked()
        self._update_node_priority_locked(node, now_m)

        if (self.high_lru.size() + self.normal_lru.size()) >= self.high_watermark:
            self._reaper_wake_event.set()

        return node, True, evicted_list

    def put(
        self,
        key: str,
        value: Dict[str, Any],
        priority: float = 5.0,
        ttl_minutes: int = 60,
        persist_payload: Optional[str] = None,
        record_id: Optional[str] = None,
        persist_to_wal: bool = True,
        sync_wait: bool = True,
        verify_active_registry: bool = False,
    ) -> CacheNode:
        """
        Algorithm 9: RAM-First PUT + Async/Synced WAL Persistence.
        Acquires cache_lock (Order #2), inserts into HashMap + segmented LRU,
        optionally re-checks immutable machine registry under cache_lock (Req 7),
        then enqueues onto E2 persistence queue -> CRC32 WAL + fsync -> SQLite.
        """
        node: Optional[CacheNode] = None
        rid = ""
        # Brief wait if cache is full only with in-flight uncommitted nodes
        for _ in range(20):
            try:
                with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
                    if verify_active_registry and not self.registry.is_active(key):
                        raise KeyError(f"Machine '{key}' is deleted or inactive under cache_lock")
                    node, inserted, _ = self._put_in_ram_locked(
                        key=key,
                        value=value,
                        priority=priority,
                        ttl_minutes=ttl_minutes,
                        record_id=record_id or "",
                        initial_state=PState.RAM_STORED,
                        requires_wal=bool(persist_to_wal),
                        checkpointed=False,
                    )
                    rid = node.record_id
                    self.events.add(
                        "RAM_INSERT",
                        f"{key} rid={rid} tier={node.tier} bucket=#{self.hash_map.bucket_of(key)} state=RAM_STORED ({'new MRU' if inserted else 'updated in place'})",
                    )
                    break
            except CacheCapacityError:
                if not persist_to_wal or self.queue_paused or self.hold_sqlite:
                    raise
                time.sleep(0.01)

        if node is None:
            raise CacheCapacityError(f"Cache capacity full; could not evict committed entry for '{key}'")

        if persist_to_wal:
            if persist_payload:
                decoded = kv_decode(persist_payload)
                if "exp_ts" not in decoded:
                    decoded["exp_ts"] = str(node.expires_ts)
                payload = kv_encode(decoded)
                op_type = decoded.get("t", "K")
            else:
                payload = kv_encode(
                    {
                        "t": "K",
                        "rid": rid,
                        "key": key,
                        "prio": str(priority),
                        "exp_ts": str(node.expires_ts),
                        "val": json.dumps(value, default=str)[:512],
                    }
                )
                op_type = "K"
            self._enqueue_persistence(op_type, key, rid, payload, wait_sync=sync_wait)

        return node

    def get_warm(self, key: str) -> Tuple[Optional[Dict[str, Any]], str, float]:
        """Fast exclusive cache_lock RAM lookup for warm GETs without touching SQLite."""
        t0 = time.perf_counter()
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            node = self.hash_map.find(key)
            if node is None:
                return None, "Miss", 0.0
            if node.is_expired(now_m / 1000.0):
                if self._is_evictable_locked(node):
                    self._list_for_tier(node.tier).remove(node)
                    self.hash_map.erase(key)
                    self.expired_count += 1
                    self.events.add("CACHE_TTL_EXPIRED", f"{key} rid={node.record_id}", "warn")
                return None, "Expired", 0.0

            node.frequency += 1
            node.last_access = now_m / 1000.0
            node.last_access_ts = now_m
            self._list_for_tier(node.tier).move_to_front(node)
            self._update_node_priority_locked(node, now_m)

            elapsed_ms = round(max(0.005, (time.perf_counter() - t0) * 1000), 3)
            self.hit_count += 1
            self.total_cache_latency_ms += elapsed_ms

            result = dict(node.value)
            result["_storage_source"] = "Hybrid Cache"
            result["_latency_ms"] = elapsed_ms
            result["_hybrid_score"] = node.calculate_hybrid_score()
            result["_eviction_priority"] = node.eviction_priority
            result["_pstate"] = node.state
            result["_bucket"] = self.hash_map.bucket_of(key)
            return result, "Hybrid Cache", elapsed_ms

    def get(self, key: str, db: Session) -> Tuple[Optional[Dict[str, Any]], str, float]:
        """
        Algorithm 8: GET Request Processing with exclusive cache_lock (Req 5).
        1. Check E1 HashMap + TTL under exclusive cache_lock; on hit, move_to_front in O(1).
        2. On miss, query active Machine in SQLite persistent storage and warm E1 RAM cache.
        """
        t0 = time.perf_counter()

        # 1. Primary RAM Cache lookup (exclusive cache_lock; no shared lock used)
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            node = self.hash_map.find(key)
            if node is not None:
                if node.is_expired(now_m / 1000.0):
                    if self._is_evictable_locked(node):
                        self._list_for_tier(node.tier).remove(node)
                        self.hash_map.erase(key)
                        self.expired_count += 1
                        self.events.add("CACHE_TTL_EXPIRED", f"{key} rid={node.record_id}", "warn")
                else:
                    node.frequency += 1
                    node.last_access = now_m / 1000.0
                    node.last_access_ts = now_m
                    self._list_for_tier(node.tier).move_to_front(node)
                    self._update_node_priority_locked(node, now_m)

                    elapsed_ms = round(max(0.005, (time.perf_counter() - t0) * 1000), 3)
                    self.hit_count += 1
                    self.total_cache_latency_ms += elapsed_ms
                    self.events.add("CACHE_HIT", f"{key} bucket=#{self.hash_map.bucket_of(key)} ({elapsed_ms}ms)")
                    self._push_wal_feed(f"GET-{self.hit_count}", "GET", key, "CACHE_HIT", f"{elapsed_ms}ms")

                    result = dict(node.value)
                    result["_storage_source"] = "Hybrid Cache"
                    result["_latency_ms"] = elapsed_ms
                    result["_hybrid_score"] = node.calculate_hybrid_score()
                    result["_eviction_priority"] = node.eviction_priority
                    result["_pstate"] = node.state
                    result["_bucket"] = self.hash_map.bucket_of(key)
                    return result, "Hybrid Cache", elapsed_ms

        # 2. Cache MISS -> Fallback to SQLite Persistent Storage
        self.miss_count += 1
        self.events.add("CACHE_MISS", f"{key} -> querying SQLite", "warn")

        from backend.models import Machine, MachineReading
        machine = db.query(Machine).filter(Machine.id == key, Machine.active == 1).first()

        if not machine:
            elapsed_ms = round(max(0.01, (time.perf_counter() - t0) * 1000), 3)
            self.total_sqlite_latency_ms += elapsed_ms
            return None, "Not Found", elapsed_ms

        recent_rows = (
            db.query(MachineReading)
            .filter(MachineReading.machine_id == key)
            .order_by(MachineReading.timestamp.desc())
            .limit(15)
            .all()
        )
        latest_reading = recent_rows[0] if recent_rows else None
        recent_dicts = [
            {
                "id": r.id,
                "machine_id": r.machine_id,
                "temperature": r.temperature,
                "vibration": r.vibration,
                "pressure": r.pressure,
                "flow_rate": r.flow_rate,
                "rpm": r.rpm,
                "operational_hours": r.operational_hours,
                "timestamp": r.timestamp,
            }
            for r in reversed(recent_rows)
        ]

        data = {
            "id": machine.id,
            "name": machine.name,
            "type": machine.type,
            "line": machine.line,
            "status": machine.status,
            "temp": latest_reading.temperature if latest_reading else 70.0,
            "vibration": latest_reading.vibration if latest_reading else 2.0,
            "pressure": latest_reading.pressure if latest_reading else 150.0,
            "rpm": latest_reading.rpm if latest_reading else 1500,
            "flow_rate": latest_reading.flow_rate if latest_reading else 10.0,
            "hours": machine.operational_hours,
            "anomaly_score": machine.anomaly_score,
            "priority": machine.priority,
            "storage": machine.storage,
            "issue_detected": machine.issue_detected,
            "recommendation": machine.recommendation,
            "_recent_readings": recent_dicts,
        }

        elapsed_ms = round(max(0.01, (time.perf_counter() - t0) * 1000), 3)
        self.total_sqlite_latency_ms += elapsed_ms

        # Warm up E1 RAM cache from SQLite (no redundant WAL write needed on read)
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            warm_node, _, _ = self._put_in_ram_locked(
                key=key,
                value=data,
                priority=machine.priority,
                ttl_minutes=settings.CACHE_DEFAULT_TTL_MINUTES,
                initial_state=PState.PERSISTED,
                requires_wal=False,
                checkpointed=True,
            )
            hybrid_sc = warm_node.calculate_hybrid_score()
            ev_prio = warm_node.eviction_priority

        self._push_wal_feed(f"SQL-{self.miss_count}", "GET", key, "SQLITE_FETCH", f"{elapsed_ms}ms")

        data["_storage_source"] = "SQLite Persistent"
        data["_latency_ms"] = elapsed_ms
        data["_hybrid_score"] = hybrid_sc
        data["_eviction_priority"] = ev_prio
        data["_pstate"] = PState.PERSISTED
        data["_bucket"] = self.hash_map.bucket_of(key)
        return data, "SQLite Persistent", elapsed_ms

    def evict_lowest_score(self) -> Optional[str]:
        """Algorithm 7: O(1) Two-LRU tail eviction (TTL-expired first, then normal_lru tail)."""
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            victim, reason, score = self._select_victim_locked(now_m)
            if not victim:
                return None
            self._evict_node_locked(victim, reason, score, now_m)
            return victim.key

    def invalidate(self, key: str) -> bool:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_m = now_ms()
            self._drain_touches_locked(now_m)
            node = self.hash_map.erase(key)
            if not node:
                return False
            self._list_for_tier(node.tier).remove(node)
            self.delete_count += 1
            self.events.add("RAM_DELETE", f"{key} removed from RAM cache (SQLite intact)")
            self._push_wal_feed("DEL", "INVALIDATE", key, "CACHE_REMOVED", "0.02ms")
            return True

    def delete_with_wal(self, key: str, hard: bool = False, sync_wait: bool = True) -> bool:
        """Writes a DEL WAL record and removes the cache entry from RAM (Req 8)."""
        removed = self.invalidate(key)
        rid = f"DEL-{key}-{now_ms()}"
        payload = kv_encode({"t": "D", "rid": rid, "id": key, "key": key, "hard": "1" if hard else "0"})
        self._enqueue_persistence("D", key, rid, payload, wait_sync=sync_wait, feed_op="DEL")
        return removed

    # ------------------------------------------------------------------
    # E2 Crash Recovery, Storage Delay, Flush & Crash Simulation
    # ------------------------------------------------------------------
    def replay_wal_recovery(self, restore_cache: bool = True) -> Dict[str, Any]:
        """
        Algorithm 10: Authentic Crash Recovery (WAL Inspect + Replay + Absolute-TTL Cache Restoration).
        1. Inspect edgevault.wal: detect clean shutdown vs torn tail (truncate at tail) vs mid-log corruption (alert, do NOT truncate).
        2. Read checkpoint_lsn from SQLite meta table.
        3. Replay valid WAL entries with LSN > checkpoint_lsn in ascending order, skipping duplicates and out-of-order LSNs.
        4. Restore non-expired cached entries honoring stored absolute `exp_ts` (never extending TTL), plus SQLite hot set.
        """
        t0 = now_ms()
        self.db_bridge.open()

        info = Wal.inspect(self.wal.path)
        clean_shutdown = bool(info["clean_shutdown"])
        torn_tail_truncated = False
        if info["torn_tail"] and info["truncate_offset"] is not None:
            self.wal.truncate_torn_tail(info["truncate_offset"])
            torn_tail_truncated = True
            self.events.add(
                "TORN_TAIL_TRUNCATED",
                f"Truncated torn WAL tail at byte offset {info['truncate_offset']}",
                "warn",
            )
            info = Wal.inspect(self.wal.path)

        if info["midlog_corruption"]:
            self.wal_truncation_blocked = True
            self.events.add(
                "WAL_MIDLOG_CORRUPTION",
                f"Detected mid-log WAL corruption ({info['bad_count']} bad block(s) at {info['bad_records']}); refusing silent truncation",
                "error",
            )

        self.events.add(
            "CLEAN_SHUTDOWN_VERIFIED" if clean_shutdown else "UNCLEAN_END_RECOVERY",
            "Clean shutdown marker found" if clean_shutdown else "No clean shutdown marker (crash or torn tail recovery)",
            "info" if clean_shutdown else "warn",
        )

        self.wal.open()

        ckpt_lsn = self.db_bridge.checkpoint_lsn()
        valid_ents = info["data_entries"]
        bad_ents = info["bad_count"]

        replayed = 0
        duplicates = 0
        out_of_order = 0
        failed = 0
        last_replayed = ckpt_lsn
        wal_pending = sum(1 for e in valid_ents if e["lsn"] > ckpt_lsn)

        max_lsn = ckpt_lsn
        last_seen_replay_lsn = 0
        wal_kv_state: Dict[str, Dict[str, Any]] = {}

        for e in valid_ents:
            lsn = e["lsn"]
            if lsn <= last_seen_replay_lsn:
                out_of_order += 1
                self.out_of_order_skipped += 1
                self.events.add("WAL_OUT_OF_ORDER_SKIPPED", f"Skipped out-of-order LSN {lsn} <= {last_seen_replay_lsn}", "warn")
                continue
            last_seen_replay_lsn = lsn
            if lsn > max_lsn:
                max_lsn = lsn

            kv = kv_decode(e["payload"])
            op_t = kv.get("t", "")
            k_id = kv.get("id") or kv.get("mid") or kv.get("key") or ""
            if k_id:
                if op_t == "D":
                    wal_kv_state.pop(k_id, None)
                elif op_t in ("K", "M", "R"):
                    wal_kv_state[k_id] = {"kv": kv, "op": op_t}

            if lsn <= ckpt_lsn:
                duplicates += 1
                self.duplicates_skipped += 1
                continue

            r = self.db_bridge.apply(lsn, e["crc_hex"], e["payload"])
            if r < 0:
                failed += 1
                continue
            self.db_bridge.set_checkpoint(lsn)
            if r == 1:
                replayed += 1
            else:
                duplicates += 1
                self.duplicates_skipped += 1
            last_replayed = lsn

        self.wal.bump_lsn_at_least(max_lsn)

        restored_count = 0
        skipped_expired = 0
        if restore_cache:
            # Restore full metadata + recent readings from SQLite first, then enforce exact WAL exp_ts/state
            restored_count += self._restore_cache_from_sqlite()
            now_m = now_ms()
            with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
                for k_id, rec_info in wal_kv_state.items():
                    kv = rec_info["kv"]
                    exp_s = kv.get("exp_ts")
                    exp_ts = int(exp_s) if (exp_s and exp_s.lstrip("-").isdigit()) else None
                    if exp_ts is not None and exp_ts <= now_m:
                        existing = self.hash_map.find(k_id)
                        if existing is not None:
                            self._list_for_tier(existing.tier).remove(existing)
                            self.hash_map.erase(k_id)
                        skipped_expired += 1
                        continue
                    existing = self.hash_map.find(k_id)
                    if existing is not None:
                        if exp_ts is not None:
                            existing.expires_ts = exp_ts
                            existing.expires_at = exp_ts / 1000.0
                        continue
                    val_raw = kv.get("val")
                    if val_raw:
                        try:
                            val_dict = json.loads(val_raw)
                        except Exception:
                            val_dict = {"raw": val_raw}
                    else:
                        val_dict = {
                            "id": k_id,
                            "name": kv.get("name", k_id),
                            "type": kv.get("type", "Centrifugal Pump"),
                            "line": kv.get("line", "Line A"),
                            "status": kv.get("status", "Healthy"),
                            "temp": float(kv.get("temp", 70.0)),
                            "vibration": float(kv.get("vib", 2.0)),
                            "pressure": float(kv.get("pres", 150.0)),
                            "rpm": float(kv.get("rpm", 1500)),
                            "flow_rate": float(kv.get("flow", 10.0)),
                            "hours": float(kv.get("hrs", 1000.0)),
                            "anomaly_score": float(kv.get("anom", 0.1)),
                            "priority": float(kv.get("prio", 5.0)),
                            "storage": kv.get("storage", "Both"),
                            "issue_detected": kv.get("issue", "Nominal telemetry."),
                            "recommendation": kv.get("rec", "Standard operation cycle."),
                        }
                    self._put_in_ram_locked(
                        key=k_id,
                        value=val_dict,
                        priority=float(kv.get("prio", 5.0)),
                        ttl_minutes=settings.CACHE_DEFAULT_TTL_MINUTES,
                        expires_ts_override=exp_ts,
                        initial_state=PState.PERSISTED,
                        requires_wal=False,
                        checkpointed=True,
                    )
                    restored_count += 1

        duration = now_ms() - t0
        rep = {
            "status": "SUCCESS",
            "segments_replayed": len(valid_ents),
            "active_cache_entries_restored": self.count(),
            "corrupted_blocks": bad_ents,
            "wal_state": "Synchronized with SQLite persistent storage (WAL + fsync)",
            "checkpoint_lsn": ckpt_lsn,
            "wal_total": len(valid_ents) + bad_ents,
            "wal_valid": len(valid_ents),
            "wal_corrupt": bad_ents,
            "wal_pending": wal_pending,
            "replayed": replayed,
            "duplicates_skipped": duplicates,
            "out_of_order_skipped": out_of_order,
            "failed": failed,
            "last_replayed_lsn": last_replayed,
            "restored_to_cache": restored_count,
            "skipped_expired": skipped_expired,
            "clean_shutdown": clean_shutdown,
            "torn_tail_truncated": torn_tail_truncated,
            "midlog_corruption": info["midlog_corruption"],
            "duration_ms": duration,
        }
        self.last_recovery = rep
        self.events.add(
            "CRASH_RECOVERY" if wal_pending > 0 else "CACHE_RESTORED",
            f"checkpoint_lsn={ckpt_lsn} wal_valid={len(valid_ents)} replayed={replayed} duplicates_skipped={duplicates} out_of_order={out_of_order} corrupt={bad_ents} restored_to_RAM={restored_count}",
            "warn" if (wal_pending > 0 or info["midlog_corruption"]) else "info",
        )
        return rep

    def _restore_cache_from_sqlite(self) -> int:
        """Restores hot/priority active machine records from this engine's own SQLite DB into E1 HashMap + two-LRU."""
        restored = 0
        candidates: List[Tuple[float, Dict[str, Any]]] = []
        try:
            with _acquire_lock(self.db_bridge.lock, "db_bridge.lock", self.lock_timeout_sec):
                self.db_bridge._ensure_open_unlocked()
                c = self.db_bridge.conn.cursor()
                c.execute(
                    """
                    SELECT id, name, type, line, status, anomaly_score, priority,
                           operational_hours, storage, issue_detected, recommendation
                    FROM machines
                    WHERE active = 1
                    ORDER BY priority DESC
                    LIMIT ?
                    """,
                    (self.max_entries,),
                )
                rows = c.fetchall()
                for row in rows:
                    mid, mname, mtype, mline, mstatus, manom, mprio, mhrs, mstor, missue, mrec = row
                    if mstatus in ["Abnormal", "Maintenance Required"] or mstor in ["Both", "Hybrid Cache"]:
                        c.execute(
                            """
                            SELECT id, temperature, vibration, pressure, flow_rate, rpm, operational_hours, timestamp
                            FROM machine_readings
                            WHERE machine_id = ?
                            ORDER BY timestamp DESC
                            LIMIT 15
                            """,
                            (mid,),
                        )
                        recent_rows = c.fetchall()
                        latest = recent_rows[0] if recent_rows else None
                        recent_dicts = [
                            {
                                "id": rr[0],
                                "machine_id": mid,
                                "temperature": rr[1],
                                "vibration": rr[2],
                                "pressure": rr[3],
                                "flow_rate": rr[4],
                                "rpm": rr[5],
                                "operational_hours": rr[6],
                                "timestamp": rr[7],
                            }
                            for rr in reversed(recent_rows)
                        ]
                        val = {
                            "id": mid,
                            "name": mname,
                            "type": mtype,
                            "line": mline,
                            "status": mstatus,
                            "temp": latest[1] if latest else 70.0,
                            "vibration": latest[2] if latest else 2.0,
                            "pressure": latest[3] if latest else 150.0,
                            "flow_rate": latest[4] if latest else 10.0,
                            "rpm": latest[5] if latest else 1500,
                            "hours": mhrs,
                            "anomaly_score": manom,
                            "priority": mprio,
                            "storage": mstor or "Both",
                            "issue_detected": missue,
                            "recommendation": mrec,
                            "_recent_readings": recent_dicts,
                        }
                        candidates.append((float(mprio), val))

            with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
                for prio, val in candidates:
                    if (self.high_lru.size() + self.normal_lru.size()) >= self.max_entries:
                        break
                    mid = val["id"]
                    if self.hash_map.find(mid) is not None:
                        continue
                    self._put_in_ram_locked(
                        key=mid,
                        value=val,
                        priority=prio,
                        ttl_minutes=settings.CACHE_DEFAULT_TTL_MINUTES,
                        initial_state=PState.PERSISTED,
                        requires_wal=False,
                        checkpointed=True,
                    )
                    restored += 1
        except Exception as e:
            print(f"[CacheEngine] Restore from SQLite notice: {e}")
        return restored

    def simulate_delay(self, ms: int = 5000) -> Dict[str, Any]:
        """Pauses the persistence worker for `ms` milliseconds to demonstrate RAM=STORED, SQLite=PENDING."""
        self._ensure_running()
        now = now_ms()
        if self.delay_until > now:
            return {"ok": False, "error": "storage delay already active"}
        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            self.queue_paused = True
        self.delay_until = now + max(100, ms)
        self.events.add(
            "STORAGE_DELAY_STARTED",
            f"persistence worker paused for {ms} ms (RAM = STORED, SQLite = PENDING)",
            "warn",
        )
        until = self.delay_until

        def _resume():
            while now_ms() < until and not self.abort_flag and self.delay_until == until:
                time.sleep(0.05)
            if self.delay_until == until:
                self.delay_until = 0
                with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
                    self.queue_paused = False
                self.events.add("STORAGE_DELAY_ENDED", "persistence worker resumed; draining queue -> WAL -> SQLite")

        threading.Thread(target=_resume, daemon=True).start()
        return {"ok": True, "delay_ms": ms, "resume_at": until, "ram": "STORED", "sqlite": "PENDING"}

    def flush_queue(self) -> Dict[str, Any]:
        """Unpauses and drains persistence queue -> WAL -> SQLite, then runs integrity check & snapshot before WAL truncation."""
        self._ensure_running()
        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            before = len(self.queue)
            self.queue_paused = False
        self.hold_sqlite = False
        self.delay_until = 0
        self.events.add("FLUSH_REQUESTED", f"flushing {before} queued items")

        t0 = time.time()
        while time.time() - t0 < 10.0:
            with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
                q_len = len(self.queue)
            if q_len == 0 and not self.worker_busy and not self.unapplied_wal:
                break
            time.sleep(0.02)

        ckpt = self.db_bridge.checkpoint_lsn()
        truncated = self._verified_truncate_wal(ckpt)
        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            q_after = len(self.queue)
        return {
            "ok": True,
            "flushed_items": before,
            "queue_depth": q_after,
            "checkpoint_lsn": self.db_bridge.checkpoint_lsn(),
            "wal_entries": self.wal.entries_count,
            "wal_truncated": truncated,
            "wal_truncation_blocked": self.wal_truncation_blocked,
        }

    def simulate_crash(self, mode: str = "wal_window") -> Dict[str, Any]:
        """Simulates process crash: wipes RAM cache while preserving WAL + SQLite on disk."""
        self._ensure_running()
        if mode == "wal_window":
            self.hold_sqlite = True
            self.events.add("CRASH_PREPARE", "SQLite apply held: WAL commits remain unapplied to SQLite", "warn")

        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            ram_count = self.high_lru.size() + self.normal_lru.size()
            self.high_lru.clear()
            self.normal_lru.clear()
            self.hash_map.clear()

        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            qd = len(self.queue)
            self.queue.clear()

        wal_only = len(self.unapplied_wal)
        wal_entries = self.wal.entries_count
        ck = self.db_bridge.checkpoint_lsn()
        self.state = "CRASHED"
        self.events.add(
            "CRASH_SIMULATED",
            f"RAM cache wiped ({ram_count} entries), queued={qd}, wal_only_unapplied={wal_only}",
            "error",
        )
        rep = {
            "ok": True,
            "mode": mode,
            "ram_records_lost": ram_count,
            "queued_items_lost_before_wal": qd,
            "wal_committed_not_in_sqlite": wal_only,
            "wal_entries_on_disk": wal_entries,
            "sqlite_checkpoint_lsn": ck,
        }
        self.last_crash = rep
        return rep

    def _push_wal_feed(
        self,
        wal_id: str,
        op: str,
        key: str,
        status: str,
        latency: str,
        lsn: int = 0,
        crc32: str = "",
    ):
        entry = {
            "id": wal_id,
            "lsn": lsn,
            "crc32": crc32,
            "op": op,
            "key": key,
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "time": datetime.now().strftime("%H:%M:%S"),
            "status": status,
            "latency": latency,
        }
        self._recent_wal_feed.appendleft(entry)

    # ------------------------------------------------------------------
    # E2 IN-MEMORY KEY-VALUE STORE COMMAND INTERFACE
    # ------------------------------------------------------------------
    def kv_set(self, key: str, value: Any, ex: Optional[int] = 3600, priority: float = 5.0) -> str:
        ttl_minutes = max(1, int(ex / 60)) if ex else 60
        if isinstance(value, str):
            try:
                val_obj = json.loads(value)
            except Exception:
                val_obj = {"raw": value}
        else:
            val_obj = value

        payload = kv_encode({"t": "K", "rid": f"{key}-{now_ms()}", "key": key, "prio": str(priority)})
        self.put(key, val_obj, priority=priority, ttl_minutes=ttl_minutes, persist_payload=payload)
        return "OK"

    def kv_get(self, key: str, db: Optional[Session] = None) -> Tuple[Any, str, float]:
        if db is None:
            t0 = time.perf_counter()
            with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
                node = self.hash_map.find(key)
                if node is not None:
                    if node.is_expired():
                        if self._is_evictable_locked(node):
                            self._list_for_tier(node.tier).remove(node)
                            self.hash_map.erase(key)
                            self.expired_count += 1
                        return None, "Expired", round((time.perf_counter() - t0) * 1000, 3)
                    node.frequency += 1
                    node.last_access = time.time()
                    node.last_access_ts = now_ms()
                    self._list_for_tier(node.tier).move_to_front(node)
                    lat = round(max(0.005, (time.perf_counter() - t0) * 1000), 3)
                    self.hit_count += 1
                    self.total_cache_latency_ms += lat
                    return node.value, "Primary Cache (RAM)", lat
                self.miss_count += 1
                return None, "Not Found", round(max(0.005, (time.perf_counter() - t0) * 1000), 3)

        data, source, lat = self.get(key, db)
        return data, source, lat

    def kv_del(self, key: str) -> int:
        return 1 if self.invalidate(key) else 0

    def kv_exists(self, key: str) -> int:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            node = self.hash_map.find(key)
            if node and not node.is_expired():
                return 1
            return 0

    def kv_ttl(self, key: str) -> int:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            node = self.hash_map.find(key)
            if not node:
                return -2
            if node.is_expired():
                return -2
            return max(0, int(node.expires_at - time.time()))

    def kv_expire(self, key: str, seconds: int) -> int:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            node = self.hash_map.find(key)
            if not node:
                return 0
            now_s = time.time()
            node.ttl_seconds = max(1, int(seconds))
            node.expires_at = now_s + node.ttl_seconds
            node.expires_ts = int(node.expires_at * 1000)
            return 1

    def kv_keys(self, pattern: str = "*") -> List[str]:
        import fnmatch
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            now_s = time.time()
            keys = []
            for n in self.high_lru.to_list() + self.normal_lru.to_list():
                if not n.is_expired(now_s):
                    if pattern == "*" or fnmatch.fnmatch(n.key, pattern):
                        keys.append(n.key)
            return keys

    def kv_dbsize(self) -> int:
        return self.count()

    def kv_flushdb(self) -> str:
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            self.high_lru.clear()
            self.normal_lru.clear()
            self.hash_map.clear()
        self.events.add("RAM_FLUSH", "RAM cache cleared via FLUSHDB", "warn")
        self._push_wal_feed("FLUSH", "FLUSHDB", "*", "RAM_CLEARED", "0.05ms")
        return "OK"

    def kv_info(self) -> Dict[str, Any]:
        cached_count = self.count()
        total_ops = self.hit_count + self.miss_count
        hit_ratio = round((self.hit_count / total_ops) * 100, 1) if total_ops > 0 else 0.0
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            head = self.dll.head()
            tail = self.dll.tail()
        return {
            "server": {
                "engine_version": "7.2-EdgeVault-Hybrid-E1E2",
                "engine_type": "FNV-1a Chained HashMap + Two-LRU (high/normal) (E1)",
                "os": "Windows / Cross-Platform (Lock-Ordered RLock + Async Persistence Worker)",
                "tcp_port": 5000,
                "uptime_in_seconds": int(time.time() - self._start_epoch),
            },
            "memory": {
                "used_memory_human": f"{round(cached_count * 0.05 + 1.2, 2)} MB",
                "maxmemory": f"{settings.CACHE_CAPACITY_MB} MB",
                "maxmemory_policy": "two-lru-o1-tail (high_cap=30%, watermarks=80%/90%)",
                "hash_buckets": self.hash_map.bucket_count(),
                "mru_head": head.key if head else None,
                "lru_tail": tail.key if tail else None,
            },
            "persistence": {
                "persistence_engine": "E2 CRC32 WAL (fsync) + SQLite WAL Mode (edgevault.db)",
                "wal_path": str(self.wal.path),
                "wal_status": "Blocked (checkpoint failures)" if self.wal_truncation_blocked else "Enabled (CRC32 + os.fsync)",
                "checkpoint_lsn": self.db_bridge.checkpoint_lsn(),
                "wal_last_lsn": self.wal.last_lsn(),
                "wal_entries_active": self.wal.entries_count,
                "wal_bytes": self.wal.bytes_count,
            },
            "stats": {
                "total_commands_processed": total_ops + self.put_count + self.delete_count,
                "keyspace_hits": self.hit_count,
                "keyspace_misses": self.miss_count,
                "hit_rate_percentage": hit_ratio,
                "evicted_keys": self.eviction_count,
                "ttl_expired_keys": self.expired_count,
            },
            "keyspace": {
                "db0": {
                    "keys": cached_count,
                    "avg_ttl_seconds": int(self.ttl_ms / 1000),
                }
            },
        }

    def execute_kv_command(self, raw_cmd: str, db: Optional[Session] = None) -> Dict[str, Any]:
        parts = raw_cmd.strip().split()
        if not parts:
            return {"error": "Empty command"}

        cmd = parts[0].upper()
        args = parts[1:]
        start_t = time.perf_counter()

        try:
            if cmd == "PING":
                res, src = "PONG", "RAM"
            elif cmd == "SET":
                if len(args) < 2:
                    return {"error": "ERR wrong number of arguments for 'set' command"}
                key = args[0]
                val_tokens = []
                ex_sec = 3600
                priority = 5.0
                i = 1
                while i < len(args):
                    if args[i].upper() == "EX" and i + 1 < len(args):
                        ex_sec = int(args[i + 1])
                        i += 2
                    elif args[i].upper() == "PRIORITY" and i + 1 < len(args):
                        priority = float(args[i + 1])
                        i += 2
                    else:
                        val_tokens.append(args[i])
                        i += 1
                val_str = " ".join(val_tokens) if val_tokens else ""
                res = self.kv_set(key, val_str, ex=ex_sec, priority=priority)
                src = "Primary RAM + WAL fsync"
            elif cmd == "GET":
                if len(args) < 1:
                    return {"error": "ERR wrong number of arguments for 'get' command"}
                val, src, _ = self.kv_get(args[0], db)
                res = val
            elif cmd == "DEL":
                if len(args) < 1:
                    return {"error": "ERR wrong number of arguments for 'del' command"}
                res, src = self.kv_del(args[0]), "RAM"
            elif cmd == "EXISTS":
                if len(args) < 1:
                    return {"error": "ERR wrong number of arguments for 'exists' command"}
                res, src = self.kv_exists(args[0]), "RAM"
            elif cmd == "TTL":
                if len(args) < 1:
                    return {"error": "ERR wrong number of arguments for 'ttl' command"}
                res, src = self.kv_ttl(args[0]), "RAM"
            elif cmd == "EXPIRE":
                if len(args) < 2:
                    return {"error": "ERR wrong number of arguments for 'expire' command"}
                res, src = self.kv_expire(args[0], int(args[1])), "RAM"
            elif cmd == "KEYS":
                pat = args[0] if args else "*"
                res, src = self.kv_keys(pat), "RAM"
            elif cmd == "DBSIZE":
                res, src = self.kv_dbsize(), "RAM"
            elif cmd == "FLUSHDB":
                res, src = self.kv_flushdb(), "RAM"
            elif cmd == "INFO":
                res, src = self.kv_info(), "Engine Stats"
            elif cmd == "EVICT":
                evicted = self.evict_lowest_score()
                res = f"Evicted lowest score key: {evicted}" if evicted else "Cache is empty"
                src = "Algorithm 7 Eviction"
            elif cmd == "RECOVER":
                res, src = self.replay_wal_recovery(), "Algorithm 10 WAL Replay"
            else:
                return {"error": f"ERR unknown command '{cmd}'"}

            latency_ms = round(max(0.005, (time.perf_counter() - start_t) * 1000), 3)
            return {
                "command": raw_cmd,
                "result": res,
                "source": src,
                "latency_ms": latency_ms,
                "status": "OK",
            }
        except Exception as e:
            return {"error": f"Execution error: {str(e)}"}

    # ------------------------------------------------------------------
    # Statistics & Full Engine State Snapshot
    # ------------------------------------------------------------------
    def get_stats(self, persistent_records_count: int = 20000) -> Dict[str, Any]:
        total_requests = self.hit_count + self.miss_count
        hit_rate = round((self.hit_count / total_requests * 100), 1) if total_requests > 0 else 0.0
        miss_rate = round((100.0 - hit_rate), 1) if total_requests > 0 else 0.0

        cached_count = self.count()
        occupancy_mb = min(settings.CACHE_CAPACITY_MB, max(1 if cached_count > 0 else 0, int(cached_count * 4)))
        occupancy_pct = round((cached_count / max(1, self.max_entries)) * 100, 1)

        avg_cache_lat = (
            round(self.total_cache_latency_ms / self.hit_count, 3) if self.hit_count > 0 else 0.0
        )
        avg_sqlite_lat = (
            round(self.total_sqlite_latency_ms / self.miss_count, 3) if self.miss_count > 0 else 0.0
        )

        return {
            "capacity_mb": settings.CACHE_CAPACITY_MB,
            "occupancy_mb": occupancy_mb,
            "occupancy_pct": occupancy_pct,
            "cached_records_count": cached_count,
            "persistent_records_count": persistent_records_count,
            "hit_count": self.hit_count,
            "miss_count": self.miss_count,
            "hit_rate": hit_rate,
            "miss_rate": miss_rate,
            "avg_cache_latency_ms": avg_cache_lat,
            "avg_persistent_latency_ms": avg_sqlite_lat,
            "eviction_count": self.eviction_count,
            "wal_segments": self.wal.entries_count if self.wal.is_open() else self.db_bridge.count("wal_log"),
            "wal_status": f"WAL + fsync (LSN {self.wal.last_lsn()} / Ckpt {self.db_bridge.checkpoint_lsn()})",
        }

    def state_json(self) -> Dict[str, Any]:
        now_m = now_ms()
        with _acquire_lock(self._lock, "cache_lock", self.lock_timeout_sec):
            self._drain_touches_locked(now_m)
            nodes = self.high_lru.to_list() + self.normal_lru.to_list()
            head = self.dll.head()
            tail = self.dll.tail()
            formatted_nodes = []
            for i, n in enumerate(nodes):
                self._update_node_priority_locked(n, now_m, i, len(nodes))
                d = n.to_dict()
                d["position"] = i
                d["bucket"] = self.hash_map.bucket_of(n.key)
                formatted_nodes.append(d)
            high_size = self.high_lru.size()
            normal_size = self.normal_lru.size()

        with _acquire_lock(self.queue_lock, "queue_lock", self.lock_timeout_sec):
            q_size = len(self.queue)
            q_paused = self.queue_paused

        return {
            "now": now_m,
            "system": {
                "state": self.state,
                "worker": {
                    "paused": q_paused,
                    "hold_sqlite": self.hold_sqlite,
                    "busy": self.worker_busy,
                    "delay_active": self.delay_until > now_m,
                    "delay_remaining_ms": max(0, self.delay_until - now_m),
                    "consecutive_checkpoint_failures": self.consecutive_checkpoint_failures,
                    "wal_truncation_blocked": self.wal_truncation_blocked,
                },
            },
            "cache": {
                "capacity": self.max_entries,
                "high_cap": self.high_cap,
                "high_watermark": self.high_watermark,
                "low_watermark": self.low_watermark,
                "high_size": high_size,
                "normal_size": normal_size,
                "size": len(formatted_nodes),
                "buckets": self.hash_map.bucket_count(),
                "hits": self.hit_count,
                "misses": self.miss_count,
                "evictions": self.eviction_count,
                "demotions": self.demotion_count,
                "ttl_expired": self.expired_count,
                "mru_head": head.key if head else None,
                "lru_tail": tail.key if tail else None,
                "nodes": formatted_nodes,
                "evictions_history": list(self.eviction_history)[-12:],
            },
            "storage": {
                "sqlite_wal_mode": True,
                "db_path": str(settings.DB_PATH),
                "wal_path": str(settings.WAL_PATH),
                "wal_open": self.wal.is_open(),
                "wal_entries": self.wal.entries_count,
                "wal_bytes": self.wal.bytes_count,
                "lsn": self.wal.last_lsn(),
                "checkpoint_lsn": self.db_bridge.checkpoint_lsn(),
                "checkpoint_ts": self.db_bridge.checkpoint_ts(),
                "wal_only_unapplied": len(self.unapplied_wal),
                "duplicates_skipped": self.duplicates_skipped,
                "out_of_order_skipped": self.out_of_order_skipped,
                "queue_size": q_size,
                "wal_log_rows": self.db_bridge.count("wal_log"),
                "machines_rows": self.db_bridge.count("machines"),
                "readings_rows": self.db_bridge.count("machine_readings"),
            },
            "last_recovery": self.last_recovery,
            "last_crash": self.last_crash,
            "checkpoint_alerts": list(self.checkpoint_alerts),
            "recent_events": self.events.recent(30),
        }


# Global Singleton Registry, Cache & Persistence Engine Instances
machine_registry = MachineRegistry()
hybrid_cache = HybridStorageCache(
    table_size=64,
    max_entries=settings.CACHE_MAX_ENTRIES,
    ttl_ms=settings.CACHE_DEFAULT_TTL_MINUTES * 60 * 1000,
    registry=machine_registry,
)

#!/usr/bin/env python3
"""
EdgeVault In-Memory KV Store CLI (E2 Engine)
Interactive command-line tool to query and test the EdgeVault E2 In-Memory KV Store
and SQLite Persistence Engine.
"""

import sys
import json
import urllib.request
import urllib.error

API_URL = "http://127.0.0.1:5000/api/kv/command"

def execute_cmd(cmd_str):
    data = json.dumps({"command": cmd_str}).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.URLError as e:
        # Fallback to direct memory if server is not running
        try:
            from backend.cache import hybrid_cache
            from backend.database import SessionLocal
            db = SessionLocal()
            return hybrid_cache.execute_kv_command(cmd_str, db=db)
        except Exception:
            return {"error": f"Connection failed to {API_URL}. Ensure EdgeVault server is running."}

def print_help():
    print("""
EdgeVault In-Memory KV Store Commands:
  PING                        - Health ping (returns PONG)
  SET key value [EX sec] [PRIORITY p] - Set key in Primary RAM & log to WAL
  GET key                     - Get value (from Primary RAM or Secondary SQLite)
  DEL key                     - Remove key from RAM Cache
  EXISTS key                  - Check if key exists (returns 1 or 0)
  TTL key                     - Get remaining time-to-live in seconds
  EXPIRE key seconds          - Set key expiry in seconds
  KEYS [pattern]              - List all active keys in Primary RAM
  DBSIZE                      - Get count of keys in Primary RAM
  FLUSHDB                     - Clear all keys in Primary RAM
  INFO                        - Show engine & memory statistics
  EVICT                       - Trigger Algorithm 7 minimum score eviction
  RECOVER                     - Trigger Algorithm 10 crash recovery from WAL
  help                        - Show this help message
  exit / quit                 - Exit KV-CLI
""")

def format_output(res_obj):
    if "error" in res_obj:
        return f"(error) {res_obj['error']}"

    result = res_obj.get("result")
    source = res_obj.get("source", "RAM")
    lat = res_obj.get("latency_ms", 0.0)

    prefix = f"[{source} • {lat}ms]"

    if result is None:
        return f"(nil) {prefix}"
    if isinstance(result, bool):
        return f"(integer) {1 if result else 0} {prefix}"
    if isinstance(result, int):
        return f"(integer) {result} {prefix}"
    if isinstance(result, list):
        if not result:
            return f"(empty list or set) {prefix}"
        lines = [f"{i+1}) \"{k}\"" for i, k in enumerate(result)]
        lines.append(f"     {prefix}")
        return "\n".join(lines)
    if isinstance(result, dict):
        return f"{prefix}\n" + json.dumps(result, indent=2)
    return f"\"{result}\" {prefix}"

def main():
    print("=" * 65)
    print("  EdgeVault In-Memory KV Store (E2 Engine)")
    print("  Primary: RAM Chained HashMap | Secondary: SQLite + WAL (E3)")
    print("  Type 'help' for command list, 'exit' to quit.")
    print("=" * 65)

    if len(sys.argv) > 1:
        cmd_str = " ".join(sys.argv[1:])
        resp = execute_cmd(cmd_str)
        print(format_output(resp))
        return

    while True:
        try:
            cmd = input("edgevault-kv:5000> ").strip()
            if not cmd:
                continue
            if cmd.lower() in ("exit", "quit"):
                print("Bye!")
                break
            if cmd.lower() == "help":
                print_help()
                continue

            resp = execute_cmd(cmd)
            print(format_output(resp))
        except (KeyboardInterrupt, EOFError):
            print("\nBye!")
            break

if __name__ == "__main__":
    main()

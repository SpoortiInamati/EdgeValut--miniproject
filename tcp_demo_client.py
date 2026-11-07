#!/usr/bin/env python3
"""
EdgeVault TCP Demo Client
==========================
Auto-demonstrates every engine feature from the PPT review:
  - Primary vs Secondary memory distinction
  - PUT (WAL + fsync + HashMap + LRU)
  - GET (cache hit from primary RAM)
  - GET miss → secondary SQLite fetch → promote to primary RAM
  - DEL (WAL logged, SQLite updated, cache evicted)
  - FLUSH (Algorithm 7 min-score eviction)
  - RECOVER (WAL crash recovery, Port F: DBMS → DSA)
  - ALERTS (ML engine Port H anomaly detection)
  - STATS (compare primary vs secondary memory)
  - KEYS (see keys in RAM vs disk)
"""
import socket
import time
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

AUTO_MODE = "--auto" in sys.argv or not sys.stdin.isatty()

def pause_step():
    if AUTO_MODE:
        time.sleep(1.2)
    else:
        pause_step()

HOST = "localhost"
PORT = 9000

RESET  = "\033[0m"
BOLD   = "\033[1m"
CYAN   = "\033[96m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
MAGENTA= "\033[95m"
DIM    = "\033[2m"

def banner(title):
    print(f"\n{BOLD}{CYAN}{'='*65}{RESET}")
    print(f"{BOLD}{CYAN}  {title}{RESET}")
    print(f"{BOLD}{CYAN}{'='*65}{RESET}\n")

def send_recv(sock, cmd, pause=0.8):
    print(f"{GREEN}>> {RESET}{BOLD}{cmd}{RESET}")
    sock.sendall((cmd + "\n").encode())
    time.sleep(pause)
    data = b""
    sock.settimeout(3.0)
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
            if data.endswith(b"> ") or data.endswith(b">\n"):
                break
    except socket.timeout:
        pass
    reply = data.decode(errors="replace")
    # strip the trailing prompt
    for suffix in ["\n> ", "\r\n> ", "> "]:
        if reply.endswith(suffix):
            reply = reply[:-len(suffix)]
    print(reply.strip())
    print()
    return reply

def main():
    print(f"{BOLD}{MAGENTA}")
    print("╔══════════════════════════════════════════════════════════════╗")
    print("║      EdgeVault — TCP Demo Client                            ║")
    print("║      Demonstrating all PPT Sprint-1 features                ║")
    print("╚══════════════════════════════════════════════════════════════╝")
    print(RESET)

    try:
        s = socket.create_connection((HOST, PORT), timeout=5)
    except ConnectionRefusedError:
        print(f"{RED}ERROR: TCP server not reachable at {HOST}:{PORT}{RESET}")
        print("Start it first:  python tcp_server.py")
        sys.exit(1)

    s.settimeout(5)
    # Read initial banner
    time.sleep(1)
    init = b""
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            init += chunk
            if init.endswith(b"> "):
                break
    except socket.timeout:
        pass
    print(init.decode(errors="replace"))

    # ─── 1. HELP ───────────────────────────────────────────────────────────
    banner("STEP 1 — HELP: All available TCP commands")
    send_recv(s, "HELP")
    pause_step()

    # ─── 2. STATS (empty baseline) ─────────────────────────────────────────
    banner("STEP 2 — STATS: Baseline — primary RAM vs secondary disk")
    send_recv(s, "STATS")
    pause_step()

    # ─── 3. PUT — write to primary + secondary ─────────────────────────────
    banner("STEP 3 — PUT: Write to primary memory (RAM) with WAL persistence")
    machines = [
        ('machine:PMP-101', '{"temperature":78,"vibration":3.5,"pressure":185,"rpm":1750,"flow_rate":12,"operational_hours":3200}'),
        ('machine:CMP-220', '{"temperature":91,"vibration":7.8,"pressure":210,"rpm":1900,"flow_rate":10,"operational_hours":5100}'),
        ('machine:MTR-317', '{"temperature":65,"vibration":1.2,"pressure":160,"rpm":1400,"flow_rate":15,"operational_hours":800}'),
    ]
    for key, json_body in machines:
        send_recv(s, f"PUT {key} {json_body} 120", pause=1.5)
    pause_step()

    # ─── 4. GET — primary memory hit ───────────────────────────────────────
    banner("STEP 4 — GET: Primary memory hit (RAM — Chained HashMap)")
    send_recv(s, "GET machine:PMP-101", pause=0.8)
    send_recv(s, "GET machine:CMP-220", pause=0.8)
    pause_step()

    # ─── 5. KEYS — show primary vs secondary locations ─────────────────────
    banner("STEP 5 — KEYS: See which keys are in RAM vs disk")
    send_recv(s, "KEYS")
    pause_step()

    # ─── 6. Demonstrate secondary memory fetch ─────────────────────────────
    banner("STEP 6 — Secondary Memory Fetch: Evict then GET (disk → RAM)")
    print(f"{YELLOW}Flushing all entries from primary memory to force a secondary memory fetch...{RESET}\n")
    for _ in range(5):   # flush multiple times to clear cache
        send_recv(s, "FLUSH", pause=0.4)
    print(f"\n{YELLOW}Now GET machine:PMP-101 — should come from SECONDARY MEMORY (SQLite disk){RESET}\n")
    send_recv(s, "GET machine:PMP-101", pause=1.0)
    pause_step()

    # ─── 7. STATS after writes ─────────────────────────────────────────────
    banner("STEP 7 — STATS: After PUT+GET — compare hit/miss counters")
    send_recv(s, "STATS")
    pause_step()

    # ─── 8. PUT anomalous machine → trigger ML alert ───────────────────────
    banner("STEP 8 — ML Engine (Port C/H): High-anomaly reading → ALERT")
    print(f"{YELLOW}Writing a critical machine reading (high temp + vibration)...{RESET}\n")
    send_recv(s,
        'PUT machine:PMP-CRIT {"temperature":98,"vibration":9.5,"pressure":230,"rpm":2100,"flow_rate":6,"operational_hours":7200} 60',
        pause=3.0)   # give ML time to score
    print(f"\n{YELLOW}Checking ALERTS (ML engine port H output)...{RESET}\n")
    send_recv(s, "ALERTS", pause=0.8)
    pause_step()

    # ─── 9. DEL — WAL logged ───────────────────────────────────────────────
    banner("STEP 9 — DEL: Remove from primary RAM, WAL-log in secondary disk")
    send_recv(s, "DEL machine:MTR-317")
    send_recv(s, "KEYS")
    pause_step()

    # ─── 10. WAL Crash Recovery ────────────────────────────────────────────
    banner("STEP 10 — RECOVER: WAL replay (Port F: DBMS → DSA)")
    print(f"{YELLOW}Simulating crash recovery — replaying secondary memory WAL into primary RAM...{RESET}\n")
    send_recv(s, "RECOVER", pause=1.0)
    pause_step()

    # ─── 11. Final STATS ───────────────────────────────────────────────────
    banner("STEP 11 — Final STATS: Full picture of both memory systems")
    send_recv(s, "STATS")

    # ─── Goodbye ──────────────────────────────────────────────────────────
    send_recv(s, "QUIT", pause=0.5)
    s.close()

    print(f"\n{BOLD}{GREEN}╔══════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{BOLD}{GREEN}║  Demo complete! All PPT features demonstrated successfully.  ║{RESET}")
    print(f"{BOLD}{GREEN}╚══════════════════════════════════════════════════════════════╝{RESET}\n")

if __name__ == "__main__":
    main()

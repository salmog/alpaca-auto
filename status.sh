#!/usr/bin/env bash
# Quick health check — reads /root/alpaca_ingest/health.json and prints summary
set -euo pipefail

HEALTH=/root/alpaca_ingest/health.json

if [[ ! -f "$HEALTH" ]]; then
    echo "✗ No health.json yet — is data-monitor.service running?"
    echo "  systemctl status data-monitor"
    exit 2
fi

# Use python for reliable JSON parsing (no jq dependency)
/root/alpaca_ingest/venv/bin/python3 - "$HEALTH" <<'EOF'
import json, sys
from datetime import datetime, timezone

with open(sys.argv[1]) as f:
    s = json.load(f)

GREEN  = "\033[32m"
YELLOW = "\033[33m"
RED    = "\033[31m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

color = GREEN if s["overall"] == "ok" else (YELLOW if s["overall"] == "degraded" else RED)
print(f"\n{BOLD}═══ ALPACA DATA PIPELINE STATUS ═══{RESET}")
print(f"Checked: {s['checked_at']}  |  market_hours={s['market_hours']}")
print(f"Overall: {color}{BOLD}{s['overall'].upper()}{RESET}")

if s["issues"]:
    print(f"\n{YELLOW}Issues ({len(s['issues'])}):{RESET}")
    for i, issue in enumerate(s["issues"], 1):
        print(f"  [{i}] {issue}")
else:
    print(f"  {GREEN}✓ all checks passing{RESET}")

print(f"\n{BOLD}Freshness:{RESET}")
for tf, info in s["freshness"].items():
    age_h = (info.get("age_sec") or 0) / 3600
    icon = "✓" if info["status"] == "ok" else "✗"
    c    = GREEN if info["status"] == "ok" else RED
    print(f"  {c}{icon}{RESET} {tf:<8}  age={age_h:>6.1f}h  last={info.get('last_ts')}")

print(f"\n{BOLD}Critical tickers:{RESET}")
for sym, info in s["critical_tickers"].items():
    icon = "✓" if info["ok"] else "✗"
    c    = GREEN if info["ok"] else RED
    miss = f"missing={info['missing']}" if info["missing"] else "all timeframes present"
    print(f"  {c}{icon}{RESET} {sym:<6}  {miss}")

cov = s["coverage"]
print(f"\n{BOLD}CSV coverage:{RESET} {cov['db_total']}/{cov['csv_total']} in DB")
if cov["missing_count"] > 0:
    print(f"  {YELLOW}{cov['missing_count']} missing — sample: {cov['missing_sample']}{RESET}")

svc = s["service"]
icon = "✓" if svc.get("alive") else "✗"
c    = GREEN if svc.get("alive") else RED
print(f"\n{BOLD}alpaca-ingest service:{RESET} {c}{icon}{RESET} {svc}")
EOF

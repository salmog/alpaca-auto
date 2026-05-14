# Real-Time Ingestion Monitoring Guide

## 📊 Monitor Ingestion While Running

Here are multiple ways to track progress while `full_ingest.py`, `vix_init.py`, or `daily_update.py` are running.

---

## ✅ Method 1: Real-Time Log Monitoring (Recommended)

### Watch Live Log Updates

```bash
# In a separate terminal, monitor the log file in real-time
tail -f /root/alpaca_ingest/full_ingest.log
```

**What to look for:**

```
2026-04-26 19:21:29,940 - __main__ - INFO - STARTING ALPACA 7-YEAR HISTORICAL DATA INGESTION
2026-04-26 19:21:29,943 - __main__ - INFO - Loaded 1460 tickers
2026-04-26 19:21:29,998 - __main__ - INFO - --- Batch 1 ---
2026-04-26 19:21:29,998 - __main__ - INFO - Processing 100 symbols: ['UPRO', 'SPXL', ...]
2026-04-26 19:21:30,350 - __main__ - INFO - ✓ Batch 1 complete: 5,000 rows inserted
2026-04-26 19:21:35,000 - __main__ - INFO - --- Batch 2 ---
```

**Key indicators:**
- ✅ `STARTING` = Beginning
- ✅ `Batch N complete` = Progress (shows row count)
- ✅ `INGESTION COMPLETE` = Finished
- ❌ `ERROR` or `FAILED` = Problem (check details)

### Follow with Color Highlighting

```bash
# Show errors in red, progress in green
tail -f /root/alpaca_ingest/full_ingest.log | grep --color=always "Batch\|ERROR\|complete\|COMPLETE"
```

### Watch Log Size (Indicates Progress)

```bash
# Check log file size growing
watch -n 5 ls -lh /root/alpaca_ingest/full_ingest.log
```

---

## ✅ Method 2: Database Monitoring (Best for Progress)

### Watch Rows Being Inserted

**Open a NEW terminal and run this repeatedly:**

```bash
# Quick check - rows in database
psql -U postgres -d alpaca_data -c "SELECT COUNT(*) as total_rows FROM bars;"
```

**For continuous monitoring:**

```bash
# Watch rows increase every 10 seconds
watch -n 10 'psql -U postgres -d alpaca_data -c "SELECT COUNT(*) as rows_inserted FROM bars; SELECT COUNT(DISTINCT symbol) as symbols FROM bars;"'
```

**Expected progression (over 4-8 hours):**
```
 rows_inserted
---------------
            0   ← Start
       10,000   ← ~5 min
      100,000   ← ~30 min
    1,000,000   ← ~2 hours
   10,000,000   ← ~4 hours
  100,000,000   ← ~8 hours (goal: 100-150M)
```

### Track Symbols Covered

```bash
# How many unique tickers have been processed?
psql -U postgres -d alpaca_data -c "SELECT COUNT(DISTINCT symbol) FROM bars;"
```

### See Latest Data

```bash
# Most recent bars inserted
psql -U postgres -d alpaca_data -c "
  SELECT symbol, MAX(timestamp) as latest, COUNT(*) as row_count 
  FROM bars 
  GROUP BY symbol 
  ORDER BY MAX(timestamp) DESC 
  LIMIT 10;"
```

### Calculate Progress

```bash
# Quick progress estimate
psql -U postgres -d alpaca_data << EOF
WITH stats AS (
  SELECT 
    COUNT(*) as total_rows,
    COUNT(DISTINCT symbol) as unique_symbols,
    MAX(timestamp) as latest_time,
    MIN(timestamp) as earliest_time
  FROM bars
)
SELECT 
  total_rows,
  unique_symbols,
  latest_time,
  ROUND(100.0 * total_rows / 150000000, 2) as progress_percent
FROM stats;
EOF
```

---

## ✅ Method 3: Process Monitoring

### Check if Script is Running

```bash
# See the process
ps aux | grep full_ingest.py | grep -v grep
```

**Output when running:**
```
root 12345  50.0  3.2 500000 128000 ?  S  19:21   1:45 python full_ingest.py
```

**Output when finished:**
```
(empty - process completed)
```

### Monitor CPU & Memory Usage

```bash
# Real-time system resources
top -p $(pgrep -f full_ingest.py)
```

Or watch in background:

```bash
# Monitor in separate terminal
watch -n 5 'ps aux | grep full_ingest.py | grep -v grep || echo "Process not running"'
```

---

## ✅ Method 4: Batch Progress Indicator

### Extract Batch Progress from Log

```bash
# Show current batch number
tail -20 /root/alpaca_ingest/full_ingest.log | grep "--- Batch"
```

### Count Completed Batches

```bash
# How many batches completed successfully?
grep "complete:" /root/alpaca_ingest/full_ingest.log | wc -l

# Show batches with row counts
grep "complete:" /root/alpaca_ingest/full_ingest.log | tail -10
```

---

## ✅ Method 5: Automated Progress Dashboard

### Create a Progress Script

Save as `monitor_progress.sh`:

```bash
#!/bin/bash
while true; do
  clear
  echo "========================================================================"
  echo "ALPACA DATA INGESTION PROGRESS"
  echo "========================================================================"
  echo ""
  
  # Check if process running
  if ps aux | grep -q "[p]ython full_ingest.py"; then
    echo "Status: 🟢 RUNNING"
  else
    echo "Status: 🔴 NOT RUNNING"
  fi
  echo ""
  
  # Database stats
  echo "Database Statistics:"
  psql -U postgres -d alpaca_data -t -c "
    SELECT 
      'Total Rows: ' || COUNT(*) || ' (Goal: 100-150M)',
      'Unique Symbols: ' || COUNT(DISTINCT symbol),
      'Progress: ' || ROUND(100.0 * COUNT(*) / 150000000, 1) || '%'
    FROM bars;"
  echo ""
  
  # Latest log entry
  echo "Latest Log Entry:"
  tail -3 /root/alpaca_ingest/full_ingest.log
  echo ""
  
  # Memory/CPU
  echo "System Resources:"
  ps aux | grep "[p]ython full_ingest" | awk '{printf "CPU: %s%%, Memory: %s MB\n", $3, $6}'
  echo ""
  echo "---------- (updates every 10 seconds, press Ctrl+C to exit) ----------"
  sleep 10
done
```

**Run it:**

```bash
chmod +x monitor_progress.sh
./monitor_progress.sh
```

---

## ✅ Method 6: Current Status Commands

### One-Line Status Check

```bash
echo "=== Status ===" && \
(ps aux | grep -q "[p]ython full_ingest" && echo "✓ Running" || echo "✗ Not running") && \
echo "=== Rows ===" && \
psql -U postgres -d alpaca_data -t -c "SELECT COUNT(*) FROM bars;" && \
echo "=== Latest Log ===" && \
tail -5 /root/alpaca_ingest/full_ingest.log | tail -1
```

### Quick Health Check

```bash
# Everything at once
bash << 'EOF'
echo "Ingestion Health Check"
echo "======================"
echo -n "Process: "
if pgrep -f "full_ingest.py" > /dev/null; then echo "✓ RUNNING"; else echo "✗ STOPPED"; fi
echo -n "Database: "
if psql -U postgres -d alpaca_data -c "SELECT 1" > /dev/null 2>&1; then echo "✓ CONNECTED"; else echo "✗ FAILED"; fi
echo -n "Rows: "
psql -U postgres -d alpaca_data -t -c "SELECT COUNT(*) FROM bars;"
echo -n "Symbols: "
psql -U postgres -d alpaca_data -t -c "SELECT COUNT(DISTINCT symbol) FROM bars;"
EOF
```

---

## 📋 Complete Monitoring Command List

| Goal | Command |
|------|---------|
| **Live log** | `tail -f full_ingest.log` |
| **Row count** | `psql -U postgres -d alpaca_data -c "SELECT COUNT(*) FROM bars;"` |
| **Unique symbols** | `psql -U postgres -d alpaca_data -c "SELECT COUNT(DISTINCT symbol) FROM bars;"` |
| **Is running?** | `ps aux \| grep python \| grep full_ingest` |
| **Progress %** | `psql -U postgres -d alpaca_data -c "SELECT ROUND(100.0*COUNT(*)/150000000,1) FROM bars;"` |
| **CPU/Memory** | `top -p $(pgrep -f full_ingest.py)` |
| **Latest bars** | `psql -U postgres -d alpaca_data -c "SELECT * FROM bars ORDER BY timestamp DESC LIMIT 5;"` |
| **Error summary** | `grep ERROR full_ingest.log \| tail -10` |
| **Batch progress** | `grep "--- Batch" full_ingest.log` |
| **Time running** | `ps -o etime= -p $(pgrep -f full_ingest.py)` |

---

## 🔄 Two-Terminal Setup (Recommended)

**Terminal 1 - Run ingestion:**
```bash
cd /root/alpaca_ingest && source venv/bin/activate
python full_ingest.py
```

**Terminal 2 - Monitor progress:**
```bash
# Option A: Watch logs
tail -f /root/alpaca_ingest/full_ingest.log

# Option B: Watch database (better for real progress)
watch -n 10 'psql -U postgres -d alpaca_data -c "SELECT COUNT(*) as rows, COUNT(DISTINCT symbol) as symbols FROM bars;"'

# Option C: Interactive dashboard
./monitor_progress.sh
```

---

## ⏱️ Expected Timeline

| Milestone | ETA | Action |
|-----------|-----|--------|
| Start | 0:00 | Script begins |
| First 100K rows | 0:30 | Monitor database |
| First 1M rows | 2:00 | Still on track |
| 10M rows | 4:00 | Halfway there |
| 50M+ rows | 6:00 | Final stretch |
| **Complete** | **8:00** | Check validation |

---

## 🚨 What to Do If Stuck

### Check for errors

```bash
grep -i "error\|failed\|401\|429" /root/alpaca_ingest/full_ingest.log | tail -20
```

### Common issues

| Error | Meaning | Solution |
|-------|---------|----------|
| `401 Authorization Required` | Invalid API credentials | Update credentials in full_ingest.py |
| `429 Too Many Requests` | Rate limited | Script auto-waits 60s, then retries |
| `Connection refused` | Database down | `sudo systemctl start postgresql` |
| `No module named alpaca` | Missing dependency | `pip install -r requirements.txt` |

### Kill stuck process

```bash
# If ingestion is frozen
pkill -f full_ingest.py

# Then restart
python full_ingest.py
```

---

## 📊 Log File Locations

| Log | Purpose | Path |
|-----|---------|------|
| Ingestion | Equity data ingest | `/root/alpaca_ingest/full_ingest.log` |
| VIX | VIX data ingest | `/root/alpaca_ingest/vix_init.log` |
| Daily | Daily updates | `/root/alpaca_ingest/daily_update.log` |
| Database | DB initialization | `/root/alpaca_ingest/db_init.log` |
| Validation | Data quality | `/root/alpaca_ingest/validation.log` |
| Monitoring | Health checks | `/root/alpaca_ingest/monitor.log` |

---

## ✨ Pro Tips

### Tip 1: Continuous monitoring in background

```bash
# Run in background, saves to file
(while true; do echo "$(date): $(psql -U postgres -d alpaca_data -t -c 'SELECT COUNT(*) FROM bars;') rows"; sleep 60; done) >> ingestion_progress.txt &
```

### Tip 2: Email alerts on completion

```bash
# After ingestion completes, send email
python full_ingest.py && mail -s "Ingestion Complete" you@example.com < /dev/null
```

### Tip 3: Slack notification

```bash
# Post to Slack when done
python full_ingest.py && curl -X POST -d 'text=Ingestion Complete!' $SLACK_WEBHOOK_URL
```

---

## ✅ Current Status

**Your ingestion just ran and:**
- ❌ **Failed all batches** (401 API authentication error)
- ⏹️ **Process completed** (~0.68 seconds - too fast to be real work)
- 📝 **0 rows inserted** into database

**Why?** The Alpaca API credentials are invalid.

**Next step:** Update credentials, then ingestion will start working properly. See [ALPACA_CREDENTIALS_FIX.md](ALPACA_CREDENTIALS_FIX.md)

---

**Ready to monitor?** Once you have valid credentials, use these commands to track progress!

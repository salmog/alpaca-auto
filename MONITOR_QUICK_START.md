# Real-Time Monitoring - Quick Start

## 📊 Why Your Ingestion Just Completed (But Failed)

**Status**: ❌ **All 15 batches failed**
- **Time to completion**: 0.45 seconds (too fast!)
- **Rows inserted**: 0
- **Cause**: `401 Authorization Required` - Invalid Alpaca API credentials

```
Expected: 4-8 HOURS of ingestion
Got:      0.45 SECONDS = Authentication error
```

---

## 🎯 Quick Monitoring Commands (Copy & Paste Ready)

### **Command 1: Watch the Log in Real-Time**

```bash
tail -f /root/alpaca_ingest/full_ingest.log
```

**What it shows:**
```
2026-04-26 19:21:29,940 - STARTING ALPACA 7-YEAR HISTORICAL DATA INGESTION
2026-04-26 19:21:30,005 - --- Batch 1 ---
2026-04-26 19:21:32,350 - ✓ Batch 1 complete: 5,241 rows inserted
2026-04-26 19:21:32,010 - --- Batch 2 ---
2026-04-26 19:21:34,890 - ✓ Batch 2 complete: 4,989 rows inserted
```

Press `Ctrl+C` to stop watching.

---

### **Command 2: Watch Database Rows Increase (Best Progress Indicator)**

```bash
watch -n 10 'psql -h 127.0.0.1 -U postgres -d alpaca_data -c "SELECT COUNT(*) as rows_inserted, COUNT(DISTINCT symbol) as unique_symbols FROM bars;"'
```

**What it shows (updates every 10 seconds):**
```
 rows_inserted | unique_symbols
---------------+----------------
             0 |              0  ← Starting
        50,000 |            250  ← After ~30 min
       500,000 |          1,000  ← After ~2 hours
     5,000,000 |          1,460  ← After ~4 hours
```

Press `Ctrl+C` to exit.

---

### **Command 3: One-Line Status Check (Run Anytime)**

```bash
bash << 'EOF'
echo "Status: $(pgrep -f full_ingest.py > /dev/null && echo '🟢 RUNNING' || echo '🔴 STOPPED')"
psql -h 127.0.0.1 -U postgres -d alpaca_data -c "SELECT COUNT(*) as rows, COUNT(DISTINCT symbol) as symbols, ROUND(100.0*COUNT(*)/150000000, 1) as progress_pct FROM bars;"
echo "Latest: $(tail -1 /root/alpaca_ingest/full_ingest.log | grep -o 'Batch [0-9]*\|complete\|ERROR')"
EOF
```

---

### **Command 4: Quick Progress Dashboard**

```bash
while true; do
  clear
  echo "ALPACA INGESTION PROGRESS"
  echo "=========================="
  echo ""
  psql -h 127.0.0.1 -U postgres -d alpaca_data -c "
    SELECT 
      'Rows Inserted' as metric,
      COUNT(*) as value,
      ROUND(100.0*COUNT(*)/150000000, 1)::TEXT || '%' as progress
    FROM bars;
  "
  echo ""
  echo "Process: $(pgrep -f full_ingest.py > /dev/null && echo '🟢 RUNNING' || echo '🔴 STOPPED')"
  echo "Latest batch:"
  grep "--- Batch\|complete:" /root/alpaca_ingest/full_ingest.log | tail -2
  echo ""
  echo "(updates every 5 seconds, Ctrl+C to exit)"
  sleep 5
done
```

---

### **Command 5: Database Query - Check Latest Data**

```bash
psql -h 127.0.0.1 -U postgres -d alpaca_data -c "
  SELECT symbol, timestamp, close, volume 
  FROM bars 
  ORDER BY timestamp DESC 
  LIMIT 10;
"
```

---

### **Command 6: Is Process Running?**

```bash
ps aux | grep "python full_ingest" | grep -v grep && echo "✓ Running" || echo "✗ Not running"
```

---

### **Command 7: Check Batch Progress**

```bash
echo "Completed batches:"
grep "complete:" /root/alpaca_ingest/full_ingest.log | wc -l
echo "Total batches to process: 15"
echo ""
echo "Last 5 batches:"
grep "complete:\|ERROR" /root/alpaca_ingest/full_ingest.log | tail -5
```

---

## 📋 Two-Terminal Setup (Recommended)

**Terminal 1 - Start Ingestion:**
```bash
cd /root/alpaca_ingest && source venv/bin/activate
python full_ingest.py
```

**Terminal 2 - Monitor Progress:**
```bash
# Choose ONE of these:

# Option A (Simplest - watch log)
tail -f /root/alpaca_ingest/full_ingest.log

# Option B (Best - watch database rows)
watch -n 10 'psql -h 127.0.0.1 -U postgres -d alpaca_data -c "SELECT COUNT(*) FROM bars;"'

# Option C (Coolest - live dashboard)
while true; do clear; psql -h 127.0.0.1 -U postgres -d alpaca_data -c "SELECT COUNT(*) as rows, ROUND(100.0*COUNT(*)/150000000,1) as pct FROM bars;"; sleep 5; done
```

---

## ✅ What to Look For While Running

### **Good Signs** ✓
```
2026-04-26 19:21:30,005 - Processing 100 symbols: ['UPRO', 'SPXL', ...]
2026-04-26 19:21:32,350 - ✓ Batch 1 complete: 5,241 rows inserted
2026-04-26 19:21:32,010 - --- Batch 2 ---
```

### **Warning Signs** ⚠️
```
2026-04-26 19:21:30,005 - Request #1: Fetching 100 symbols, page_token=None
2026-04-26 19:21:35,000 - Got 429 - Rate limited, waiting 60 seconds
```
(This is NORMAL - script auto-recovers)

### **Error Signs** ✗
```
2026-04-26 19:21:30,350 - ERROR - 401 Authorization Required
```
(Stop, update credentials!)

---

## ⏱️ Expected Timeline & Indicators

| Time | Status | Indicator |
|------|--------|-----------|
| 0:00 | Starting | `STARTING ALPACA 7-YEAR HISTORICAL DATA INGESTION` |
| 0:30 | Processing Batch 1-2 | `Batch 1 complete: 5,000 rows` |
| 1:00 | ~5-10 batches done | `~50,000-100,000 rows` in database |
| 2:00 | ~50% of day 1 | `~500,000 rows` in database |
| 4:00 | Multiple days | `~5-10 million rows` |
| 6:00 | Most tickers | `~50-100 million rows` |
| 8:00 | **COMPLETE** | `INGESTION COMPLETE` + `100-150 million rows` |

---

## 🔄 Why Your Current Run Failed

Your ingestion just ran (4/26 @ 19:21) and exited in 0.45 seconds:

```
Batch 1 failed: 401 Client Error: Unauthorized
Batch 2 failed: 401 Client Error: Unauthorized
...
Batch 15 failed: 401 Client Error: Unauthorized
Total rows inserted: 0
```

**The Problem**: Invalid Alpaca API credentials

**The Solution**: See [ALPACA_CREDENTIALS_FIX.md](ALPACA_CREDENTIALS_FIX.md) to get valid credentials

---

## 🚀 Ready to Run Again?

Once you have valid Alpaca credentials:

```bash
# 1. Update credentials in full_ingest.py (lines ~26-27)
# 2. Save the file
# 3. Run ingestion again:

cd /root/alpaca_ingest && source venv/bin/activate
python full_ingest.py  # Now it will ACTUALLY ingest data!

# 4. In another terminal, monitor:
watch -n 10 'psql -h 127.0.0.1 -U postgres -d alpaca_data -c "SELECT COUNT(*) as rows FROM bars;"'
```

---

## 📚 Full Monitoring Guide

For more details, see [MONITORING_GUIDE.md](MONITORING_GUIDE.md) with:
- Advanced commands
- Custom dashboards
- Troubleshooting
- Performance tuning

---

**Current Status**: ⏸️ **Waiting for valid Alpaca credentials**  
**Next Action**: Update API credentials, then re-run ingestion  
**Monitoring Ready**: All commands above are ready to use!

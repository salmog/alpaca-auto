# Quick Reference & Operations Guide

## 🚀 Quick Commands

### Initial Setup (One-Time)

```bash
# 1. Install dependencies
cd /root/alpaca_ingest && source venv/bin/activate && pip install -r requirements.txt

# 2. Initialize database
python db_init.py

# 3. Load 7-year equity data (takes 4-8 hours)
nohup python full_ingest.py > full_ingest.out 2>&1 &

# 4. Load VIX data (takes 5-15 minutes)
python vix_init.py

# 5. Validate data
python validate_data.py

# 6. Setup systemd (requires sudo)
sudo cp alpaca-update.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable alpaca-update.timer
sudo systemctl start alpaca-update.timer
```

---

## 📊 Daily Operations

### Check Status

```bash
# Overall health
python monitor.py

# Database connectivity
python db_init.py

# Data freshness & recent ingestion
tail -20 daily_update.log

# Latest metrics
cat /root/alpaca_ingest/metrics/health_check.json | python -m json.tool
```

### Manual Daily Update

```bash
# Run immediately (normally runs via systemd daily)
python daily_update.py

# Monitor output
tail -f daily_update.log
```

### Validate Data Quality

```bash
# Check for duplicates, gaps, OHLC errors, etc.
python validate_data.py
```

---

## 🔧 Troubleshooting

### "Cannot connect to database"

```bash
# Check PostgreSQL status
sudo systemctl status postgresql

# Start if stopped
sudo systemctl start postgresql

# Verify connection
psql -U postgres -d alpaca_data -c "SELECT 1;"
```

### "Rate limit errors - 429"

```bash
# Check logs
grep "429\|rate limit" full_ingest.log

# The scripts auto-retry with 60-second backoff. Let them continue.
# Monitor progress
tail -f full_ingest.log
```

### "No data returned" for some tickers

```bash
# Check which symbols failed
grep "No bars fetched\|Error during pagination" full_ingest.log | head -20

# Some symbols may not have data in Alpaca. This is expected.
# Continue with ingestion - these symbols will just have no data.
```

### "Database is full" / Disk space errors

```bash
# Check disk usage
df -h

# Check database size
psql -U postgres -d alpaca_data -c "SELECT pg_size_pretty(pg_database_size('alpaca_data'));"

# Check table size
psql -U postgres -d alpaca_data -c "SELECT pg_size_pretty(pg_total_relation_size('bars'));"
```

### "Systemd timer not running"

```bash
# Check timer status
sudo systemctl status alpaca-update.timer

# List scheduled runs
sudo systemctl list-timers alpaca-update.timer

# Check service logs
sudo journalctl -u alpaca-update.service -n 50

# Start the timer
sudo systemctl start alpaca-update.timer

# Manually run service to test
sudo systemctl start alpaca-update.service
```

### "Data validation failures"

```bash
# Run detailed validation
python validate_data.py

# Check specific symbol
psql -U postgres -d alpaca_data -c "
SELECT timestamp, symbol, open, high, low, close 
FROM bars 
WHERE symbol = 'AAPL' AND timeframe = '1m'
ORDER BY timestamp DESC 
LIMIT 10;"
```

---

## 📈 Monitoring

### Real-Time Log Monitoring

```bash
# All ingestion logs in parallel
tail -f full_ingest.log daily_update.log validation.log

# System journal for service runs
sudo journalctl -u alpaca-update.service -f

# Specific log searches
grep "ERROR\|FATAL" daily_update.log
grep "inserted" full_ingest.log | tail -5
```

### Database Statistics

```bash
# Connect to database
psql -U postgres -d alpaca_data

-- Total rows
SELECT COUNT(*) as total_rows FROM bars;

-- Rows per symbol
SELECT symbol, COUNT(*) as row_count FROM bars GROUP BY symbol ORDER BY row_count DESC LIMIT 20;

-- Latest timestamp per symbol
SELECT symbol, MAX(timestamp) as latest FROM bars WHERE timeframe = '1m' GROUP BY symbol LIMIT 20;

-- Data age (for freshness check)
SELECT symbol, MAX(timestamp) as latest, EXTRACT(HOUR FROM NOW() - MAX(timestamp)) as age_hours 
FROM bars WHERE timeframe = '1m' GROUP BY symbol ORDER BY age_hours DESC LIMIT 10;

-- Table size
SELECT pg_size_pretty(pg_total_relation_size('bars')) as bars_table_size;

-- Exit
\q
```

### Check Index Performance

```bash
psql -U postgres -d alpaca_data

-- Index size and usage
SELECT schemaname, tablename, indexname, pg_size_pretty(pg_relation_size(indexrelid)) as index_size
FROM pg_stat_user_indexes 
WHERE tablename = 'bars';

-- Exit
\q
```

---

## 🛠️ Maintenance

### Vacuum & Analyze (Monthly)

```bash
# Manual maintenance
psql -U postgres -d alpaca_data -c "VACUUM ANALYZE bars;"

# Or add to cron for automatic monthly maintenance
# 0 2 1 * * psql -U postgres -d alpaca_data -c "VACUUM ANALYZE bars;" >> /var/log/alpaca_maintenance.log 2>&1
```

### Reindex if Fragmented (Quarterly)

```bash
psql -U postgres -d alpaca_data

-- Check index size (if > 30% larger than table, consider reindex)
SELECT 
    indexrelname,
    pg_size_pretty(pg_relation_size(indexrelid)) as size
FROM pg_stat_user_indexes 
WHERE tablename = 'bars';

-- Reindex if needed (can be slow, do during low-traffic hours)
REINDEX INDEX idx_bars_symbol_timestamp;

-- Exit
\q
```

### Backup Database (Daily)

```bash
# Manual full backup
pg_dump -U postgres -Fc alpaca_data > alpaca_data_$(date +%Y%m%d).dump

# Backup to compressed file
pg_dump -U postgres alpaca_data | gzip > alpaca_data_$(date +%Y%m%d).sql.gz

# Backup only recent data (e.g., last 7 days)
pg_dump -U postgres alpaca_data -t "bars" | gzip > alpaca_data_recent_$(date +%Y%m%d).sql.gz

# Restore from backup
pg_restore -U postgres -d alpaca_data alpaca_data_20260426.dump
```

### Clean Old Logs

```bash
# Archive logs older than 30 days
find /root/alpaca_ingest -name "*.log" -mtime +30 -exec gzip {} \;

# Delete logs older than 90 days
find /root/alpaca_ingest -name "*.log.gz" -mtime +90 -delete
```

---

## 📋 File Structure

```
/root/alpaca_ingest/
├── full_ingest.py              # Main 7-year equity ingestion
├── vix_init.py                 # VIX historical data
├── daily_update.py             # Daily incremental updates
├── db_init.py                  # Database setup & validation
├── validate_data.py            # Data quality checks
├── monitor.py                  # Health monitoring
├── alpaca-update.service       # Systemd service file
├── alpaca-update.timer         # Systemd timer (daily schedule)
├── full_tickers_list.csv       # 2000+ ticker symbols
├── requirements.txt            # Python dependencies
├── SETUP_GUIDE.md              # Comprehensive setup documentation
├── QUICK_REFERENCE.md          # This file
├── venv/                        # Python virtual environment
├── metrics/                     # Monitoring metrics (auto-created)
│   └── health_check.json
└── logs (auto-created)
    ├── full_ingest.log         # Equity ingestion log
    ├── vix_init.log            # VIX ingestion log
    ├── daily_update.log        # Daily update log
    ├── db_init.log             # Database setup log
    ├── validation.log          # Data validation log
    └── monitor.log             # Health check log
```

---

## 🚨 Emergency Procedures

### Database Corruption

```bash
# Stop daily updates
sudo systemctl stop alpaca-update.timer

# Restore from backup
pg_restore -U postgres -d alpaca_data alpaca_data_backup.dump

# Verify integrity
python validate_data.py

# Restart timer
sudo systemctl start alpaca-update.timer
```

### Out of Disk Space

```bash
# Check disk usage
df -h

# Remove old backups
rm /backups/alpaca/*-90days-old.dump

# Compress logs
find /root/alpaca_ingest -name "*.log" -exec gzip {} \;

# Or: Expand storage and run cleanup
psql -U postgres -d alpaca_data -c "VACUUM FULL ANALYZE bars;"
```

### API Rate Limit Lockout

```bash
# The scripts auto-backoff for 60 seconds on 429 errors
# Let them retry automatically - this is expected behavior

# Monitor the backoff:
grep "Rate limit\|sleeping" full_ingest.log | tail -10

# If stuck, can manually pause and resume:
# 1. Stop the script
# 2. Wait 5 minutes
# 3. Restart it (uses next_page_token to resume)
```

---

## 📞 Quick Debugging

### Test Alpaca Connectivity

```bash
python -c "
from alpaca.data.client import StockHistoricalDataClient
client = StockHistoricalDataClient('PKHT5EYS7VFD5LTI5S36V4WVYC', '5YUv3QH76iqp68H4vPxb2TjaLvocUhfqkdwHT8Tt6rVL')
print('Alpaca connection: OK')
"
```

### Test Database Connectivity

```bash
python -c "
from sqlalchemy import create_engine, text
engine = create_engine('postgresql://postgres@localhost:5432/alpaca_data')
with engine.connect() as conn:
    result = conn.execute(text('SELECT COUNT(*) FROM bars;'))
    print(f'Database rows: {result.fetchone()[0]:,}')
"
```

### Test yfinance

```bash
python -c "
import yfinance as yf
df = yf.download('^VIX', start='2026-04-25', end='2026-04-27', interval='1m')
print(f'VIX records: {len(df)}')
"
```

---

## 📊 Performance Benchmarks

Expected performance on a standard 4-core VM with SSD:

| Operation | Time | Notes |
|-----------|------|-------|
| Full 7-year equity ingest | 4-8 hours | Depends on API rate limits |
| VIX historical ingest | 5-15 min | yfinance is fast |
| Daily update (incremental) | 5-15 min | Runs at 08:00 & 20:00 UTC |
| Data validation | 5-10 min | Full table scan |
| Health check | < 1 min | Quick metrics |
| Single symbol query | < 100ms | 1-min bars, last 100 rows |
| Aggregation query (1000+ rows) | < 1s | Daily OHLC, 7 days |

---

## 🎯 Next Steps

1. **Monitor the daily runs** - Check logs after each scheduled execution
2. **Validate weekly** - Run `python validate_data.py` every Monday
3. **Health check weekly** - Run `python monitor.py` to track trends
4. **Backup monthly** - Keep encrypted backups of the database
5. **Review logs monthly** - Archive and analyze for patterns

---

## ⚡ Performance Tuning Tips

```bash
# If queries are slow, check index usage:
psql -U postgres -d alpaca_data
SELECT * FROM pg_stat_user_indexes WHERE idx_bars_symbol_timestamp;

# If inserts are slow, increase batch size:
# In daily_update.py: BATCH_INSERT_SIZE = 20000 (default 5000)

# If memory is high, reduce connection pool:
# In scripts: pool_size=5 (instead of 10)

# Disable unnecessary logging (production):
# logging.basicConfig(level=logging.WARNING)
```

---

**Version**: 1.0  
**Last Updated**: April 26, 2026  
**Status**: Production Ready

# Alpaca Market Data Ingestion Pipeline - Complete Setup Guide

## 📋 Overview

This production-grade pipeline ingests and maintains a TimescaleDB time-series database of market data:
- **full_ingest.py**: Fetches 7 years of 1-minute equity data from Alpaca API
- **vix_init.py**: Fetches 7 years of daily + 7 days of minute VIX data from yfinance
- **daily_update.py**: Lightweight script to run daily and append missing data
- **Monitoring & Utilities**: Database validation, health checks, and maintenance tools

---

## 🚀 Quick Start (5 minutes)

### 1. Install Dependencies

```bash
cd /root/alpaca_ingest
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Initialize Database

```bash
python db_init.py
```

Expected output:
```
✓ Database connection successful
✓ TimescaleDB extension is installed
✓ Created bars table
✓ Hypertable created/verified
✓ Composite index created
✓ Schema verified
```

### 3. Validate Database Setup

```bash
python validate_data.py
```

### 4. Run Health Check

```bash
python monitor.py
```

---

## 📊 Step-by-Step Deployment

### Phase 1: Initial Data Load (First-Time Only)

**Step 1.1: Initialize Database Schema**

```bash
python db_init.py
```

This script:
- Verifies TimescaleDB is installed
- Creates the `bars` hypertable if it doesn't exist
- Creates the composite index on (symbol, timestamp DESC)
- Validates the schema matches requirements
- Displays current table statistics

**Step 1.2: Ingest 7 Years of Alpaca Equity Data**

```bash
nohup python full_ingest.py > full_ingest.out 2>&1 &
tail -f full_ingest.out
```

This will:
- Load 2,000+ ticker symbols from `full_tickers_list.csv`
- Fetch 1-minute bars for the past 7 years
- Implement pagination via next_page_token for all data
- Respect rate limits (60-second backoff on 429 errors)
- Insert ~100+ million rows into the database
- **Estimated time**: 4-8 hours depending on network and database performance

Progress tracking:
```bash
# Monitor in another terminal
tail -f full_ingest.log
grep "Total rows inserted" full_ingest.log
```

**Step 1.3: Ingest Historical VIX Data**

Once `full_ingest.py` completes:

```bash
python vix_init.py
```

This will:
- Fetch 7 years of daily VIX data
- Fetch 7 days of 1-minute VIX data
- Insert into the same `bars` table with symbol='VIX'
- **Estimated time**: 5-15 minutes

**Step 1.4: Validate Data Quality**

```bash
python validate_data.py
```

This will check for:
- Duplicate bars
- OHLC validity (high >= open, etc.)
- Timestamp chronology
- Data gaps
- Volume anomalies

---

### Phase 2: Configure Daily Updates (Systemd)

**Step 2.1: Copy systemd Files**

```bash
sudo cp /root/alpaca_ingest/alpaca-update.service /etc/systemd/system/
sudo cp /root/alpaca_ingest/alpaca-update.timer /etc/systemd/system/
```

**Step 2.2: Enable and Start Timer**

```bash
# Reload systemd daemon
sudo systemctl daemon-reload

# Enable the timer to start on boot
sudo systemctl enable alpaca-update.timer

# Start the timer
sudo systemctl start alpaca-update.timer

# Verify it's running
sudo systemctl status alpaca-update.timer
```

**Step 2.3: Test the Service Manually**

```bash
# Run the service immediately (without waiting for timer)
sudo systemctl start alpaca-update.service

# Monitor the output
sudo journalctl -u alpaca-update.service -f
```

**Step 2.4: View Timer Schedule**

```bash
sudo systemctl list-timers alpaca-update.timer
```

Expected output:
```
NEXT                        LEFT     LAST PASSED UNIT
Thu 2026-04-27 08:00:00 UTC 14h left - ●    alpaca-update.timer
```

---

### Phase 3: Monitoring & Operations

**Step 3.1: Run Health Checks**

```bash
python monitor.py
```

Generates metrics file at `/root/alpaca_ingest/metrics/health_check.json`:
```json
{
  "timestamp": "2026-04-26T22:30:00+00:00",
  "overall_status": "healthy",
  "checks": {
    "connectivity": { "status": "healthy" },
    "data_freshness": { "status": "healthy", "fresh_count": 2000 },
    "ingestion_metrics": { "status": "healthy", "1_hour": 15000 },
    "log_errors": { "status": "healthy", "error_count": 0 }
  }
}
```

**Step 3.2: Check Data Statistics**

```bash
python db_init.py
```

Shows current row counts and date ranges.

**Step 3.3: Monitor Logs in Real-Time**

```bash
# Daily updates
tail -f daily_update.log

# Full ingestion
tail -f full_ingest.log

# Validation results
tail -f validation.log

# Health checks
tail -f monitor.log

# Systemd journal
sudo journalctl -u alpaca-update.service -f
```

---

## 🔍 Troubleshooting

### Issue: "Database connection refused"

**Solution**: Check if PostgreSQL is running:
```bash
sudo systemctl status postgresql
sudo systemctl start postgresql
```

### Issue: "Rate limit errors in logs"

**Solution**: The scripts automatically backoff for 60 seconds on 429 errors. Check:
```bash
grep "429\|rate limit" full_ingest.log
```

The ingestion will resume automatically.

### Issue: "TimescaleDB extension not found"

**Solution**: Install TimescaleDB:
```bash
# On Ubuntu 24.04
sudo apt-get install timescaledb-2-postgresql-16
sudo -u postgres psql -c "CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;"
```

### Issue: "No data fetched" for a symbol

**Solution**: The symbol may not have available data in Alpaca. Check the API response:
```bash
grep -A2 "Error during pagination\|No bars fetched" full_ingest.log
```

### Issue: "Gaps detected" in validate_data.py

**Solution**: Gaps are expected if the market was closed. Validate reasonable gaps:
- Market closes 16:00 UTC (stocks)
- Expected gap: 15.5-17.5 hours overnight
- Check for unusual gaps > 24 hours

---

## 📈 Expected Database Growth

- **Equity data (1-min, 2000 tickers, 7 years)**: ~100-150 million rows
- **VIX data (1-min, 7 days)**: ~8,000 rows
- **VIX data (daily, 7 years)**: ~1,800 rows
- **Total estimate**: 100+ million rows
- **Disk space**: 15-25 GB (depends on compression)
- **Query performance**: Sub-second for 1 symbol + timeframe

---

## 🎯 Daily Update Script Behavior

The `daily_update.py` script runs daily and:

1. **Queries MAX(timestamp)** for each symbol in the database
2. **Fetches only new data** from that timestamp to `datetime.now()`
3. **Handles pagination** for large batches
4. **Respects rate limits** on both Alpaca and yfinance APIs
5. **Inserts incrementally** with zero duplicates (ON CONFLICT DO NOTHING)

**Performance**: Typically completes in 5-15 minutes depending on market activity.

---

## 🛡️ Database Backup Strategy

### Manual Backup

```bash
# Full database backup
pg_dump -U postgres -Fc alpaca_data > alpaca_data_$(date +%Y%m%d).dump

# Restore from backup
pg_restore -U postgres -d alpaca_data alpaca_data_20260426.dump
```

### Recommended: Automated Backups

```bash
# Create backup directory
mkdir -p /backups/alpaca

# Add to crontab
sudo crontab -e

# Add this line (backup daily at 03:00 UTC)
0 3 * * * pg_dump -U postgres -Fc alpaca_data | gzip > /backups/alpaca/alpaca_data_$(date +\%Y\%m\%d).dump.gz
```

---

## 📝 Configuration Reference

### Environment Variables

Optional - create a `.env` file:

```bash
# .env
DATABASE_URL=postgresql://postgres@localhost:5432/alpaca_data
ALPACA_API_KEY=PKHT5EYS7VFD5LTI5S36V4WVYC
ALPACA_SECRET_KEY=5YUv3QH76iqp68H4vPxb2TjaLvocUhfqkdwHT8Tt6rVL
```

### Tuning Parameters

Edit the constants in each script:

**full_ingest.py**:
```python
BATCH_SIZE = 100          # Symbols per request (Alpaca limit: 200)
RATE_LIMIT_DELAY = 60     # Seconds to wait on 429 error
BATCH_INSERT_SIZE = 10000 # Rows per database batch
```

**daily_update.py**:
```python
BATCH_SIZE = 50           # Symbols per request
```

---

## 🧹 Maintenance Tasks

### Weekly: Validate Data Integrity

```bash
python validate_data.py
```

### Weekly: Check Health Metrics

```bash
python monitor.py
```

### Monthly: Analyze Performance

```bash
# Check slow queries (in psql)
psql -U postgres -d alpaca_data

> SELECT * FROM pg_stat_user_tables WHERE schemaname = 'public';
```

### Monthly: Reindex if Needed

```bash
# In psql, if index fragmentation > 30%:
REINDEX INDEX idx_bars_symbol_timestamp;
```

---

## 🚀 Performance Tuning

### PostgreSQL Configuration

Edit `/etc/postgresql/16/main/postgresql.conf`:

```ini
# For better performance on market data ingestion
shared_buffers = 4GB          # 25% of system RAM
effective_cache_size = 12GB   # 75% of system RAM
work_mem = 512MB
maintenance_work_mem = 1GB
checkpoint_completion_target = 0.9
wal_buffers = 16MB
default_statistics_target = 100
```

Restart PostgreSQL:
```bash
sudo systemctl restart postgresql
```

### TimescaleDB Tuning

```sql
-- In psql, connect to alpaca_data database
SELECT set_config('timescaledb.max_background_workers', '4', false);
SELECT set_config('timescaledb.max_open_chunks_per_insert', '10', false);
```

---

## 📞 Support & Documentation

### Log Files Location
- `/root/alpaca_ingest/full_ingest.log` - Initial 7-year ingestion
- `/root/alpaca_ingest/vix_init.log` - VIX historical data
- `/root/alpaca_ingest/daily_update.log` - Daily incremental updates
- `/root/alpaca_ingest/validation.log` - Data quality checks
- `/root/alpaca_ingest/monitor.log` - Health checks
- `/root/alpaca_ingest/db_init.log` - Database initialization

### Metrics File
- `/root/alpaca_ingest/metrics/health_check.json` - Latest health metrics

### Scripts Reference

| Script | Purpose | Schedule | Duration |
|--------|---------|----------|----------|
| `full_ingest.py` | 7-year equity data | Once | 4-8 hours |
| `vix_init.py` | Historical VIX data | Once | 5-15 min |
| `daily_update.py` | Daily incremental | Daily 08:00, 20:00 UTC | 5-15 min |
| `db_init.py` | Database setup | Once | < 1 min |
| `validate_data.py` | Data quality checks | Weekly | 5-10 min |
| `monitor.py` | Health monitoring | Daily | < 1 min |

---

## ✅ Deployment Checklist

- [ ] Dependencies installed: `pip install -r requirements.txt`
- [ ] Database connectivity verified: `python db_init.py`
- [ ] Initial equity data loaded: `python full_ingest.py` (completed)
- [ ] VIX data loaded: `python vix_init.py` (completed)
- [ ] Data validated: `python validate_data.py` (passed)
- [ ] Systemd service installed: `sudo cp alpaca-update.* /etc/systemd/system/`
- [ ] Timer enabled: `sudo systemctl enable alpaca-update.timer`
- [ ] Timer started: `sudo systemctl start alpaca-update.timer`
- [ ] Manual test passed: `sudo systemctl start alpaca-update.service`
- [ ] Health check green: `python monitor.py`
- [ ] Logs monitored: `tail -f daily_update.log`

---

## 🎓 Example Queries

Once data is loaded, query the database:

```bash
psql -U postgres -d alpaca_data
```

### Get latest price for a symbol
```sql
SELECT timestamp, open, high, low, close, volume 
FROM bars 
WHERE symbol = 'AAPL' AND timeframe = '1m' 
ORDER BY timestamp DESC 
LIMIT 1;
```

### Get daily OHLC aggregates
```sql
SELECT 
    DATE_TRUNC('day', timestamp) AS day,
    FIRST(open, timestamp) AS open,
    MAX(high) AS high,
    MIN(low) AS low,
    LAST(close, timestamp) AS close,
    SUM(volume) AS volume
FROM bars 
WHERE symbol = 'SPY' AND timeframe = '1m'
GROUP BY day 
ORDER BY day DESC 
LIMIT 30;
```

### Count symbols and rows
```sql
SELECT COUNT(DISTINCT symbol) as symbols, COUNT(*) as total_rows FROM bars;
```

### Find data gaps
```sql
SELECT symbol, MAX(timestamp) 
FROM bars 
WHERE timeframe = '1m' 
GROUP BY symbol 
ORDER BY MAX(timestamp) ASC 
LIMIT 10;
```

---

## 📚 Additional Resources

- [Alpaca API Documentation](https://docs.alpaca.markets/)
- [TimescaleDB Documentation](https://docs.timescale.com/)
- [SQLAlchemy Documentation](https://docs.sqlalchemy.org/)
- [PostgreSQL Documentation](https://www.postgresql.org/docs/)

---

**Last Updated**: April 26, 2026
**Version**: 1.0
**Status**: Production Ready

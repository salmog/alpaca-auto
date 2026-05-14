# Alpaca API Authentication - Credentials Resolution

## 🔴 Problem

The ingestion script is failing with:
```
401 Client Error: Unauthorized for url: https://data.alpaca.markets/v2/stocks/bars?...
```

**Root Cause**: The Alpaca API credentials are either:
1. Expired or revoked
2. Not yet activated in the Alpaca account
3. Incorrect/typo'd
4. Not permitted for the data endpoint being used

## ✅ Solution: Update Credentials

### Step 1: Get Valid Alpaca API Credentials

Visit [https://app.alpaca.markets/](https://app.alpaca.markets/) and:

1. Log into your Alpaca account
2. Go to **Developer** → **API Keys**
3. Create a new API key (or use an existing valid one)
4. Copy the **API Key** and **Secret Key**

**Note**: Ensure your account has:
- ✅ Paper trading enabled (recommended for testing)
- ✅ Market data subscription (required for historical bars)
- ✅ Data access permissions configured

### Step 2: Update the Python Scripts

Update all three ingestion scripts with your valid credentials.

#### Option A: Edit Files Directly

Replace `YOUR_API_KEY` and `YOUR_SECRET_KEY` in these files:

**[full_ingest.py](full_ingest.py)** (line ~26):
```python
API_KEY = "YOUR_API_KEY"
SECRET_KEY = "YOUR_SECRET_KEY"
```

**[daily_update.py](daily_update.py)** (line ~28):
```python
API_KEY = "YOUR_API_KEY"
SECRET_KEY = "YOUR_SECRET_KEY"
```

#### Option B: Use Environment Variables (Recommended)

Set environment variables and scripts will read them:

```bash
export ALPACA_API_KEY="YOUR_API_KEY"
export ALPACA_SECRET_KEY="YOUR_SECRET_KEY"

# Then run the script
python full_ingest.py
```

Or set them in a `.env` file:
```bash
cat > /root/alpaca_ingest/.env << EOF
ALPACA_API_KEY=YOUR_API_KEY
ALPACA_SECRET_KEY=YOUR_SECRET_KEY
EOF

# Source it before running
source /root/alpaca_ingest/.env
python full_ingest.py
```

### Step 3: Verify Credentials Work

Test the credentials quickly:

```bash
cd /root/alpaca_ingest
source venv/bin/activate

python -c "
from alpaca.data import StockHistoricalDataClient
client = StockHistoricalDataClient('YOUR_API_KEY', 'YOUR_SECRET_KEY')
print('✓ Credentials valid - ready to ingest data!')
"
```

**Expected output**:
```
✓ Credentials valid - ready to ingest data!
```

If you get another 401 error, the credentials are still invalid.

### Step 4: Retry the Ingestion

Once credentials are updated and verified:

```bash
# Clear old logs
rm -f /root/alpaca_ingest/full_ingest.log

# Start fresh ingestion
cd /root/alpaca_ingest && source venv/bin/activate
python full_ingest.py
```

Monitor progress:
```bash
tail -f /root/alpaca_ingest/full_ingest.log
```

## 🔍 Troubleshooting

### "Still getting 401?"

**Check these:**

1. **API Key format** - Should be 20 characters, uppercase alphanumeric
   ```bash
   echo "YOUR_API_KEY" | wc -c  # Should output 21 (20 chars + newline)
   ```

2. **Account status** - Login to app.alpaca.markets and verify:
   - Account is active (not suspended)
   - API keys are enabled
   - Market data subscription is active

3. **Rate limiting** - If you get many 401s quickly, your IP may be rate-limited
   ```bash
   # Wait 5 minutes before retrying
   sleep 300
   python full_ingest.py
   ```

4. **Endpoint** - Verify you're using the correct base URL:
   ```python
   BASE_URL = "https://data.alpaca.markets"  # Correct for historical data
   ```

5. **Permissions** - Ensure API key has permissions for:
   - `data` (market data access)
   - `account:read` (account access)

### "My account doesn't have market data access?"

1. Go to [app.alpaca.markets/account](https://app.alpaca.markets/account)
2. Look for "Market Data" section
3. Subscribe to the data tier you need (free tier available)
4. Wait ~5-10 minutes for activation
5. Retry authentication

### "Do I need paper trading?"

**No**, but it's recommended for testing:
- Paper accounts are free to create
- Allow testing without real money
- Have separate API keys from live accounts
- Easier to manage during development

Switch to paper mode in Alpaca:
```python
# In full_ingest.py and daily_update.py, around line 30:
BASE_URL = "https://paper-api.alpaca.markets"  # Paper trading endpoint
```

But for **historical data**, you should use:
```python
BASE_URL = "https://data.alpaca.markets"  # Historical data endpoint
```

## 📝 Current Script Status

**Files needing credential update:**
- ✏️ [full_ingest.py](full_ingest.py) - Line ~26
- ✏️ [daily_update.py](daily_update.py) - Line ~28

**Files already correct:**
- ✅ [vix_init.py](vix_init.py) - Uses yfinance (no auth needed)

## 🧪 Quick Test Template

Save this as `test_alpaca_creds.py`:

```python
#!/usr/bin/env python3
from alpaca.data import StockHistoricalDataClient, StockBarsRequest, TimeFrame
from datetime import datetime, timedelta

API_KEY = "YOUR_API_KEY"
SECRET_KEY = "YOUR_SECRET_KEY"

try:
    client = StockHistoricalDataClient(API_KEY, SECRET_KEY)
    
    # Test a simple request
    request = StockBarsRequest(
        symbol_or_symbols=["AAPL"],
        start=datetime.now() - timedelta(days=7),
        end=datetime.now(),
        timeframe=TimeFrame.Hour,
    )
    
    bars = client.get_stock_bars(request)
    print(f"✓ SUCCESS! Retrieved {len(bars)} bars for AAPL")
    print(f"  Latest bar: {bars.df.tail(1)}")
    
except Exception as e:
    print(f"✗ FAILED: {e}")
    import traceback
    traceback.print_exc()
```

Run it:
```bash
python test_alpaca_creds.py
```

## 📞 Getting Help

If credentials still don't work:

1. **Alpaca Support**: https://support.alpaca.markets/
2. **Check API Status**: https://status.alpaca.markets/
3. **Read Docs**: https://docs.alpaca.markets/

## ✨ Once Fixed

After updating credentials and verifying they work:

```bash
# Start the full 7-year ingestion (4-8 hours)
python full_ingest.py

# Monitor in another terminal
tail -f full_ingest.log

# After ~8 hours, load VIX data (5-15 min)
python vix_init.py

# Validate results
python validate_data.py
```

---

**Need help updating credentials?** Provide your valid API key and secret, and I can update the scripts for you.

---

**Last Updated**: April 26, 2026 at 19:21 UTC  
**Status**: ⏸️ AWAITING VALID ALPACA CREDENTIALS

from datetime import datetime, timedelta, timezone
from ingest import fetch, derive, bulk_insert, setup_db
from alpaca.data.timeframe import TimeFrame

setup_db()

sym   = "AAPL"
end   = datetime.now(timezone.utc)
start = end - timedelta(days=5)

print("=== 1min fetch ===")
df = fetch(sym, TimeFrame.Minute, start, end, "1min")
print(f"Rows: {len(df)}")
if not df.empty:
    print(df.head(3))

print("\n=== Derived TFs ===")
df["timeframe"] = "1min"
bulk_insert(df)
for ddf in derive(df, sym):
    tf = ddf["timeframe"].iloc[0]
    n  = bulk_insert(ddf)
    print(f"{tf}: {len(ddf)} bars -> {n} inserted")

print("\n=== Daily fetch ===")
df_d = fetch(sym, TimeFrame.Day, start, end, "1day")
df_d["timeframe"] = "1day"
n = bulk_insert(df_d)
print(f"daily: {len(df_d)} bars -> {n} inserted")

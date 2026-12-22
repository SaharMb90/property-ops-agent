"""Medallion pipeline: bronze CSV -> silver (typed, clean) -> gold (business marts).

Run:  python -m pipeline.build
Rejected rows are kept in silver.rejects with a reason; nothing is dropped silently.
"""
from pathlib import Path

import duckdb

from .generate import generate

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "warehouse.duckdb"

SILVER = """
CREATE SCHEMA silver;
CREATE TABLE silver.properties AS
  SELECT property_id, name, asset_type, city, units::INT units, base_rent::DECIMAL(10,2) base_rent
  FROM bronze.properties;

CREATE TABLE silver.leases_typed AS
  SELECT *, row_number() OVER (PARTITION BY lease_id ORDER BY unit) rn FROM (
    SELECT lease_id, property_id, unit, tenant_name, tenant_email,
      coalesce(try_strptime(start_date,'%Y-%m-%d'), try_strptime(start_date,'%d/%m/%Y'))::DATE start_date,
      try_cast(end_date AS DATE) end_date, try_cast(monthly_rent AS DECIMAL(10,2)) monthly_rent
    FROM bronze.leases);
CREATE TABLE silver.payments_typed AS
  SELECT payment_id, lease_id, try_cast(period AS DATE) period, try_cast(paid_on AS DATE) paid_on,
    try_cast(amount AS DECIMAL(10,2)) amount,
    row_number() OVER (PARTITION BY payment_id ORDER BY paid_on) rn
  FROM bronze.payments;

CREATE TABLE silver.rejects AS
  SELECT 'leases' source, lease_id record_id,
    CASE WHEN rn > 1 THEN 'duplicate' WHEN start_date IS NULL OR monthly_rent IS NULL THEN 'bad_type'
         ELSE 'unknown_property' END reason
  FROM silver.leases_typed
  WHERE rn > 1 OR start_date IS NULL OR monthly_rent IS NULL
     OR property_id NOT IN (SELECT property_id FROM silver.properties);
CREATE TABLE silver.leases AS
  SELECT * EXCLUDE (rn) FROM silver.leases_typed
  WHERE rn = 1 AND start_date IS NOT NULL AND monthly_rent IS NOT NULL
    AND property_id IN (SELECT property_id FROM silver.properties);
INSERT INTO silver.rejects
  SELECT 'payments', payment_id,
    CASE WHEN rn > 1 THEN 'duplicate' WHEN amount IS NULL THEN 'bad_type'
         WHEN amount <= 0 THEN 'non_positive_amount' ELSE 'unknown_lease' END
  FROM silver.payments_typed
  WHERE rn > 1 OR amount IS NULL OR amount <= 0 OR lease_id NOT IN (SELECT lease_id FROM silver.leases);
CREATE TABLE silver.payments AS
  SELECT * EXCLUDE (rn) FROM silver.payments_typed
  WHERE rn = 1 AND amount > 0 AND lease_id IN (SELECT lease_id FROM silver.leases);
CREATE TABLE silver.tickets AS
  SELECT ticket_id, property_id, category, priority, opened::DATE opened,
    try_cast(nullif(closed,'') AS DATE) closed FROM bronze.tickets;
DROP TABLE silver.leases_typed; DROP TABLE silver.payments_typed;
"""

GOLD = """
CREATE SCHEMA gold;
CREATE TABLE gold.months AS
  SELECT unnest(generate_series(DATE '2026-01-01', DATE '2026-11-01', INTERVAL 1 MONTH))::DATE AS month;

CREATE TABLE gold.property_month AS
  WITH billed AS (
    SELECT l.property_id, m.month, count(*) occupied, sum(l.monthly_rent) billed
    FROM silver.leases l JOIN gold.months m ON m.month BETWEEN l.start_date AND l.end_date
    GROUP BY ALL),
  paid AS (
    SELECT l.property_id, p.period AS month, sum(p.amount) collected
    FROM silver.payments p JOIN silver.leases l USING (lease_id) GROUP BY ALL)
  SELECT pr.property_id, pr.name property, pr.asset_type, pr.city, m.month, pr.units,
    coalesce(b.occupied, 0)::INT occupied,
    round(100.0 * coalesce(b.occupied, 0) / pr.units, 1)::DOUBLE occupancy_pct,
    coalesce(b.billed, 0)::DOUBLE billed, coalesce(p.collected, 0)::DOUBLE collected
  FROM silver.properties pr CROSS JOIN gold.months m
  LEFT JOIN billed b ON b.property_id = pr.property_id AND b.month = m.month
  LEFT JOIN paid p ON p.property_id = pr.property_id AND p.month = m.month;

CREATE TABLE gold.arrears AS
  WITH due AS (
    SELECT l.lease_id, sum(l.monthly_rent) due FROM silver.leases l
    JOIN gold.months m ON m.month BETWEEN l.start_date AND l.end_date GROUP BY 1),
  paid AS (SELECT lease_id, sum(amount) paid FROM silver.payments GROUP BY 1)
  SELECT l.lease_id, l.property_id, pr.name property, l.unit, l.tenant_name, l.tenant_email,
    l.monthly_rent::DOUBLE monthly_rent,
    (d.due - coalesce(p.paid, 0))::DOUBLE balance,
    round((d.due - coalesce(p.paid, 0)) / l.monthly_rent, 1)::DOUBLE months_behind
  FROM silver.leases l JOIN silver.properties pr USING (property_id)
  JOIN due d USING (lease_id) LEFT JOIN paid p USING (lease_id)
  WHERE d.due - coalesce(p.paid, 0) > 1;

CREATE TABLE gold.open_tickets AS
  SELECT t.property_id, pr.name property, t.ticket_id, t.category, t.priority, t.opened,
    date_diff('day', t.opened, DATE '2026-11-30')::INT days_open
  FROM silver.tickets t JOIN silver.properties pr USING (property_id) WHERE t.closed IS NULL;
"""

# Each check must return 0.
CHECKS = {
    "lease_id is unique": "SELECT count(*) - count(DISTINCT lease_id) FROM silver.leases",
    "payment_id is unique": "SELECT count(*) - count(DISTINCT payment_id) FROM silver.payments",
    "occupancy never exceeds 100%": "SELECT count(*) FROM gold.property_month WHERE occupancy_pct > 100",
    "every property has every month": "SELECT 55 - count(*) FROM gold.property_month",
    "arrears reconcile to billed - collected": """
        SELECT CASE WHEN abs((SELECT sum(billed - collected) FROM gold.property_month)
          - (SELECT sum(balance) FROM gold.arrears)) < 1 THEN 0 ELSE 1 END""",
    "bronze leases = silver + rejects": """
        SELECT (SELECT count(*) FROM bronze.leases) - (SELECT count(*) FROM silver.leases)
          - (SELECT count(*) FROM silver.rejects WHERE source='leases')""",
    "bronze payments = silver + rejects": """
        SELECT (SELECT count(*) FROM bronze.payments) - (SELECT count(*) FROM silver.payments)
          - (SELECT count(*) FROM silver.rejects WHERE source='payments')""",
}


def build(db: Path = DB, seed: int = 7) -> dict:
    raw = db.parent / "bronze"
    generate(raw, seed)
    db.unlink(missing_ok=True)
    con = duckdb.connect(str(db))
    con.execute("CREATE SCHEMA bronze")
    for t in ("properties", "leases", "payments", "tickets"):
        con.execute(f"CREATE TABLE bronze.{t} AS SELECT * FROM read_csv(?, all_varchar=true, header=true)",
                    [str(raw / f"{t}.csv")])
    con.execute(SILVER)
    con.execute(GOLD)
    failed = {k: v for k, q in CHECKS.items() if (v := con.execute(q).fetchone()[0]) != 0}
    if failed:
        con.close()
        raise RuntimeError(f"Data quality checks failed: {failed}")
    rejects = con.execute("SELECT source, reason, count(*) FROM silver.rejects GROUP BY ALL ORDER BY ALL").fetchall()
    con.close()
    return {"checks_passed": len(CHECKS), "rejects": rejects}


if __name__ == "__main__":
    r = build()
    print(f"{r['checks_passed']} quality checks passed")
    for source, reason, count in r["rejects"]:
        print(f"  rejected {count:>3} {source}: {reason}")

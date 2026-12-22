"""Bronze layer: synthetic source extracts for a fictional property portfolio.

All names, properties and amounts are invented. The files contain deliberate
defects (duplicates, mixed date formats, orphans, bad amounts) so that the
silver layer has something real to clean.
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

PROPERTIES = [
    # id, name, type, city, units, monthly base rent
    ("P01", "Maple Court", "student_housing", "Calgary", 120, 950),
    ("P02", "Riverside Hall", "student_housing", "Ottawa", 160, 1050),
    ("P03", "Campus North", "student_housing", "Halifax", 90, 900),
    ("P04", "Eastgate Storage", "self_storage", "Calgary", 200, 180),
    ("P05", "Harbour Storage", "self_storage", "Halifax", 150, 160),
]
FIRST = ["Ava", "Noah", "Mina", "Leo", "Sara", "Omar", "Ivy", "Kian", "Zoe", "Ravi"]
LAST = ["Hart", "Singh", "Moreau", "Karimi", "Olsen", "Diaz", "Chen", "Novak"]
CATEGORIES = ["plumbing", "electrical", "heating", "access", "cleaning"]
MONTHS = [date(2026, m, 1) for m in range(1, 12)]  # Jan-Nov 2026


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def generate(out: Path, seed: int = 7) -> None:
    rng = random.Random(seed)
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "properties.csv",
           ["property_id", "name", "asset_type", "city", "units", "base_rent"], PROPERTIES)

    leases, payments, tickets = [], [], []
    n = 0
    for pid, _, kind, _, units, rent in PROPERTIES:
        target = {"P01": .95, "P02": .91, "P03": .82, "P04": .88, "P05": .74}[pid]
        for unit in range(1, units + 1):
            if rng.random() > target:
                continue
            n += 1
            lid = f"L{n:04d}"
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            start = rng.choice(MONTHS[:4]) if rng.random() < .25 else MONTHS[0]
            end = date(2026, 8, 31) if rng.random() < .06 else date(2027, 4, 30)
            amount = round(rent * rng.uniform(.95, 1.1), 2)
            # mixed date formats, as two source systems would produce
            s = start.strftime("%d/%m/%Y") if rng.random() < .3 else start.isoformat()
            leases.append([lid, pid, f"{pid}-{unit:03d}", name,
                           f"{name.lower().replace(' ', '.')}{n}@example.com", s, end.isoformat(), amount])
            risky = rng.random() < (.16 if pid == "P03" else .07)
            for m in MONTHS:
                if not (start <= m <= end):
                    continue
                paid = amount
                if risky and m >= date(2026, 9, 1):
                    paid = 0 if rng.random() < .6 else round(amount * .5, 2)
                if paid:
                    d = m + timedelta(days=rng.randint(0, 9))
                    payments.append([f"PAY{len(payments)+1:05d}", lid, m.isoformat(), d.isoformat(), paid])
        for _ in range(units // 4):
            opened = date(2026, 6, 1) + timedelta(days=rng.randint(0, 180))
            closed = opened + timedelta(days=rng.randint(1, 30)) if rng.random() < .75 else None
            if closed and closed > date(2026, 11, 30):
                closed = None
            tickets.append([f"T{len(tickets)+1:04d}", pid, rng.choice(CATEGORIES),
                            rng.choice(["low", "medium", "high"]), opened.isoformat(),
                            closed.isoformat() if closed else ""])

    # injected defects
    leases += rng.sample(leases, 6)                                              # duplicates
    leases.append(["L9999", "P77", "P77-001", "Orphan Lease", "x@example.com", "2026-01-01", "2027-04-30", 900])
    payments += rng.sample(payments, 15)                                         # duplicates
    payments += [["PAY90001", "L0001", "2026-05-01", "2026-05-03", -950],
                 ["PAY90002", "L8888", "2026-05-01", "2026-05-03", 950],
                 ["PAY90003", "L0002", "2026-05-01", "2026-05-03", "n/a"]]
    _write(out / "leases.csv", ["lease_id", "property_id", "unit", "tenant_name", "tenant_email",
                                "start_date", "end_date", "monthly_rent"], leases)
    _write(out / "payments.csv", ["payment_id", "lease_id", "period", "paid_on", "amount"], payments)
    _write(out / "tickets.csv", ["ticket_id", "property_id", "category", "priority", "opened", "closed"], tickets)

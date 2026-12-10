"""Daily rollups + retention for heartbeat metrics.

Builds pre-aggregated per-day rows from raw cycles/checks so the dashboard
can serve history without scanning gigabytes on every request.

- Backfill: processes every closed day present in raw data without rollups.
- Idempotent: re-running a date replaces its rollup rows.
- Retention: purges raw rows older than N days, one day per transaction.

Uses only stdlib (statistics) so it runs in the agent image.

Usage:
    python rollup.py --rollup [--date YYYY-MM-DD] [--db PATH]
    python rollup.py --purge 45 [--db PATH]
"""

import argparse
import datetime
import json
import sqlite3
import statistics
import sys
from pathlib import Path

import pytz

LIMA_TZ = pytz.timezone("America/Lima")

# Decile keys d1..d9 plus extended upper percentiles (p100 == max, stored as scalar).
PERCENTILE_KEYS = (
    [f"d{i}" for i in range(1, 10)]
    + ["p50", "p90", "p95", "p96", "p97", "p98", "p99"]
)


def percentile_summary(values):
    """Computes deciles + upper percentiles for a sample. Returns {} if empty."""
    data = sorted(float(v) for v in values if v is not None)
    if not data:
        return {}
    if len(data) == 1:
        v = round(data[0], 2)
        return {k: v for k in PERCENTILE_KEYS}
    try:
        deciles = statistics.quantiles(data, n=10)  # 9 cut points d1..d9
        pct100 = statistics.quantiles(data, n=100)  # 99 cut points
        summary = {f"d{i}": round(deciles[i - 1], 2) for i in range(1, 10)}
        summary["p50"] = round(statistics.median(data), 2)
        summary["p90"] = round(pct100[89], 2)
        for p in (95, 96, 97, 98, 99):
            summary[f"p{p}"] = round(pct100[p - 1], 2)
        return summary
    except statistics.StatisticsError:
        med = round(statistics.median(data), 2)
        return {k: med for k in PERCENTILE_KEYS}


def _basic_stats(values):
    """Returns (count, avg, min, max, jitter) for a sample."""
    data = [float(v) for v in values if v is not None]
    if not data:
        return 0, None, None, None, None
    avg = round(sum(data) / len(data), 2)
    lo, hi = round(min(data), 2), round(max(data), 2)
    return len(data), avg, lo, hi, round(hi - lo, 2)


def _day_bounds(date_str):
    """Half-open [start, end) ISO bounds for a Lima date (index-friendly)."""
    start = date_str
    end = (datetime.date.fromisoformat(date_str) + datetime.timedelta(days=1)).isoformat()
    return start, end


def rollup_date(db_path, date_str):
    """Aggregates one closed day from raw tables into rollup tables."""
    day_start, day_end = _day_bounds(date_str)
    con = sqlite3.connect(db_path, timeout=30)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # --- Global cycles of the day ---
    cur.execute(
        """
        SELECT cpu_percent, ram_percent, disk_percent, ping_ms,
               cycle_duration_ms, internet_status, worker_status
        FROM monitoring_cycles
        WHERE timestamp_lima >= ? AND timestamp_lima < ?
        """,
        (day_start, day_end),
    )
    cycles = cur.fetchall()
    if not cycles:
        con.close()
        return False

    def col(name):
        return [r[name] for r in cycles]

    cpu_n, cpu_avg, cpu_min, cpu_max, cpu_jit = _basic_stats(col("cpu_percent"))
    _, ram_avg, ram_min, ram_max, _ = _basic_stats(col("ram_percent"))
    _, disk_avg, disk_min, disk_max, _ = _basic_stats(col("disk_percent"))
    _, ping_avg, ping_min, ping_max, ping_jit = _basic_stats(col("ping_ms"))
    _, cyc_avg, cyc_min, cyc_max, cyc_jit = _basic_stats(col("cycle_duration_ms"))

    net_flags = [r["internet_status"] for r in cycles]
    net_ok = sum(1 for v in net_flags if v == 1)
    net_fail = sum(1 for v in net_flags if v == 0)
    net_up = round(net_ok / len(net_flags) * 100, 2) if net_flags else 0

    worker_vals = [r["worker_status"] for r in cycles]
    worker_ok = sum(1 for v in worker_vals if v == 200)
    worker_up = round(worker_ok / len(worker_vals) * 100, 2) if worker_vals else 0
    worker_dist = {}
    for v in worker_vals:
        label = "TIMEOUT" if v is None else str(v)
        worker_dist[label] = worker_dist.get(label, 0) + 1

    cur.execute(
        """
        INSERT OR REPLACE INTO daily_global_rollups (
            date_lima, cycles, net_uptime_pct, net_ok, net_fail,
            worker_uptime_pct, worker_dist_json,
            cpu_avg, cpu_min, cpu_max, cpu_jitter, cpu_percentiles_json,
            ram_avg, ram_min, ram_max,
            disk_avg, disk_min, disk_max,
            ping_avg, ping_min, ping_max, ping_jitter, ping_percentiles_json,
            cycle_avg, cycle_min, cycle_max, cycle_jitter, cycle_percentiles_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            date_str, len(cycles), net_up, net_ok, net_fail,
            worker_up, json.dumps(worker_dist),
            cpu_avg, cpu_min, cpu_max, cpu_jit, json.dumps(percentile_summary(col("cpu_percent"))),
            ram_avg, ram_min, ram_max,
            disk_avg, disk_min, disk_max,
            ping_avg, ping_min, ping_max, ping_jit, json.dumps(percentile_summary(col("ping_ms"))),
            cyc_avg, cyc_min, cyc_max, cyc_jit, json.dumps(percentile_summary(col("cycle_duration_ms"))),
        ),
    )

    # --- Per-service checks of the day ---
    cur.execute(
        """
        SELECT s.service_name, s.status, s.latency_ms
        FROM service_checks s
        JOIN monitoring_cycles m ON s.cycle_id = m.id
        WHERE m.timestamp_lima >= ? AND m.timestamp_lima < ?
        """,
        (day_start, day_end),
    )
    checks = cur.fetchall()
    by_service = {}
    for r in checks:
        by_service.setdefault(r["service_name"], []).append(r)

    for svc, rows in by_service.items():
        statuses = [r["status"] for r in rows]
        dist = {}
        for st in statuses:
            dist[st] = dist.get(st, 0) + 1
        healthy = dist.get("healthy", 0)
        uptime = round(healthy / len(rows) * 100, 2) if rows else 0
        lat_n, lat_avg, lat_min, lat_max, lat_jit = _basic_stats([r["latency_ms"] for r in rows])
        cur.execute(
            """
            INSERT OR REPLACE INTO daily_service_rollups (
                date_lima, service_name, checks, healthy, down, error,
                timeout, unknown, uptime_pct, lat_count, lat_avg, lat_min,
                lat_max, lat_jitter, lat_percentiles_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                date_str, svc, len(rows), dist.get("healthy", 0), dist.get("down", 0),
                dist.get("error", 0), dist.get("timeout", 0), dist.get("unknown", 0),
                uptime, lat_n, lat_avg, lat_min, lat_max, lat_jit,
                json.dumps(percentile_summary([r["latency_ms"] for r in rows])),
            ),
        )

    con.commit()
    con.close()
    return True


def missing_dates(db_path):
    """Returns closed dates present in raw data without rollups, oldest first."""
    today = datetime.datetime.now(LIMA_TZ).strftime("%Y-%m-%d")
    con = sqlite3.connect(db_path, timeout=30)
    cur = con.cursor()
    cur.execute("SELECT DISTINCT substr(timestamp_lima, 1, 10) FROM monitoring_cycles WHERE substr(timestamp_lima, 1, 10) < ? ORDER BY 1", (today,))
    raw_dates = [r[0] for r in cur.fetchall()]
    cur.execute("SELECT date_lima FROM daily_global_rollups")
    done = {r[0] for r in cur.fetchall()}
    con.close()
    return [d for d in raw_dates if d not in done]


def rollup_missing(db_path, limit=None):
    """Backfills all missing closed days. Returns the processed dates."""
    pending = missing_dates(db_path)
    if limit is not None:
        pending = pending[:limit]
    for date_str in pending:
        ok = rollup_date(db_path, date_str)
        print(f"rollup {date_str}: {'ok' if ok else 'no raw data'}", flush=True)
    return pending


def purge_old_raw(db_path, retention_days):
    """Deletes raw rows older than retention_days, one day per transaction."""
    cutoff = (datetime.datetime.now(LIMA_TZ) - datetime.timedelta(days=retention_days)).strftime("%Y-%m-%d")
    con = sqlite3.connect(db_path, timeout=30)
    cur = con.cursor()
    cur.execute("SELECT DISTINCT substr(timestamp_lima, 1, 10) FROM monitoring_cycles WHERE timestamp_lima < ? ORDER BY 1", (cutoff,))
    old_dates = [r[0] for r in cur.fetchall()]
    for date_str in old_dates:
        day_start, day_end = _day_bounds(date_str)
        cur.execute(
            "DELETE FROM service_checks WHERE cycle_id IN (SELECT id FROM monitoring_cycles WHERE timestamp_lima >= ? AND timestamp_lima < ?)",
            (day_start, day_end),
        )
        cur.execute("DELETE FROM monitoring_cycles WHERE timestamp_lima >= ? AND timestamp_lima < ?", (day_start, day_end))
        con.commit()
        print(f"purged raw {date_str}", flush=True)
    con.close()
    return old_dates


def main():
    parser = argparse.ArgumentParser(description="Heartbeat daily rollups + retention")
    parser.add_argument("--db", default="data/metrics.db")
    parser.add_argument("--date", help="Roll up a single date (YYYY-MM-DD)")
    parser.add_argument("--rollup", action="store_true", help="Backfill all missing days")
    parser.add_argument("--limit", type=int, default=None, help="Max days to roll up")
    parser.add_argument("--purge", type=int, default=None, metavar="N", help="Purge raw older than N days")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"DB not found: {db_path}")
        sys.exit(1)

    if args.date:
        ok = rollup_date(str(db_path), args.date)
        print(f"rollup {args.date}: {'ok' if ok else 'no raw data'}")
    if args.rollup:
        pending = rollup_missing(str(db_path), args.limit)
        print(f"processed {len(pending)} day(s)")
    if args.purge is not None:
        purged = purge_old_raw(str(db_path), args.purge)
        print(f"purged {len(purged)} day(s)")
    if not args.date and not args.rollup and args.purge is None:
        parser.print_help()


if __name__ == "__main__":
    main()

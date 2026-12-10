"""Tests for the daily rollup + retention job (stdlib only, no server needed)."""
import datetime
import json
import sqlite3
import uuid
from unittest.mock import patch

import database
import rollup


def _seed_day(db_file, date_str, n_cycles=20, service="web", start_hour="00"):
    """Inserts n synthetic cycles + checks spread across one Lima date."""
    con = sqlite3.connect(str(db_file))
    cur = con.cursor()
    for i in range(n_cycles):
        ts = f"{date_str}T{start_hour}:{i:02d}:00-05:00"
        cid = str(uuid.uuid4())
        status = "healthy" if i % 4 else "down"
        cur.execute(
            """INSERT INTO monitoring_cycles (
                id, timestamp_lima, cpu_percent, ram_percent, ram_used_mb,
                disk_percent, container_count, internet_status, worker_status,
                cycle_duration_ms
            ) VALUES (?, ?, ?, 50.0, 100.0, 10.0, 3, 1, 200, ?)""",
            (cid, ts, 10.0 + i, 100 + i),
        )
        cur.execute(
            """INSERT INTO service_checks (
                cycle_id, service_name, status, status_code, latency_ms
            ) VALUES (?, ?, ?, ?, ?)""",
            (cid, service, status, 200 if status == "healthy" else 500, 5 + i),
        )
    con.commit()
    con.close()


def test_rollup_date_computes_service_and_global(tmp_path):
    db_file = tmp_path / "roll.db"
    with patch("database.DB_FILE", db_file):
        database.initialize_database()
    _seed_day(db_file, "2026-01-01", n_cycles=20)
    _seed_day(db_file, "2026-01-02", n_cycles=8)

    assert rollup.rollup_date(str(db_file), "2026-01-01") is True

    con = sqlite3.connect(str(db_file))
    con.row_factory = sqlite3.Row
    svc = con.execute("SELECT * FROM daily_service_rollups WHERE date_lima='2026-01-01'").fetchone()
    assert svc is not None
    assert svc["checks"] == 20
    assert svc["healthy"] == 15
    assert svc["down"] == 5
    assert svc["uptime_pct"] == 75.0
    assert svc["lat_min"] == 5.0
    assert svc["lat_max"] == 24.0
    pct = json.loads(svc["lat_percentiles_json"])
    for key in ("d1", "d5", "d9", "p50", "p90", "p95", "p96", "p97", "p98", "p99"):
        assert key in pct, key
    assert "p100" not in pct
    assert pct["p50"] == 14.5

    glob = con.execute("SELECT * FROM daily_global_rollups WHERE date_lima='2026-01-01'").fetchone()
    assert glob is not None
    assert glob["cycles"] == 20
    assert glob["cpu_min"] == 10.0
    assert glob["cpu_max"] == 29.0
    assert glob["worker_uptime_pct"] == 100.0
    con.close()


def _freeze_today(monkeypatch, year, month, day):
    """Patches datetime.datetime.now in rollup module to a fixed Lima date."""

    class FrozenDT(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(year, month, day, tzinfo=tz)

    monkeypatch.setattr(rollup.datetime, "datetime", FrozenDT)


def test_rollup_missing_skips_today_and_done_days(tmp_path, monkeypatch):
    db_file = tmp_path / "roll2.db"
    monkeypatch.setattr(database, "DB_FILE", db_file)
    database.initialize_database()
    _seed_day(db_file, "2026-01-01", n_cycles=4)
    _seed_day(db_file, "2026-01-05", n_cycles=4)  # treated as today -> skipped

    _freeze_today(monkeypatch, 2026, 1, 5)
    assert rollup.rollup_missing(str(db_file)) == ["2026-01-01"]
    # Second run: nothing missing (idempotent)
    assert rollup.rollup_missing(str(db_file)) == []


def test_purge_keeps_retention_window(tmp_path, monkeypatch):
    db_file = tmp_path / "roll3.db"
    monkeypatch.setattr(database, "DB_FILE", db_file)
    database.initialize_database()
    _seed_day(db_file, "2026-01-01", n_cycles=4)
    _seed_day(db_file, "2026-06-01", n_cycles=4)

    _freeze_today(monkeypatch, 2026, 6, 10)
    purged = rollup.purge_old_raw(str(db_file), 45)

    assert purged == ["2026-01-01"]
    con = sqlite3.connect(str(db_file))
    remaining = con.execute("SELECT DISTINCT substr(timestamp_lima,1,10) FROM monitoring_cycles").fetchall()
    con.close()
    assert [r[0] for r in remaining] == ["2026-06-01"]


def test_daily_maintenance_rolls_up_and_purges(tmp_path, monkeypatch):
    """Backend daily job: rolls up closed days and purges raw beyond retention."""
    import main as agent_main

    db_file = tmp_path / "roll4.db"
    monkeypatch.setattr(database, "DB_FILE", db_file)
    database.initialize_database()
    _seed_day(db_file, "2026-01-01", n_cycles=4)   # old: rolled up + purged
    _seed_day(db_file, "2026-06-05", n_cycles=4)   # recent: rolled up, kept raw

    _freeze_today(monkeypatch, 2026, 6, 6)
    monkeypatch.setattr(agent_main, "RAW_RETENTION_DAYS", 30)
    monkeypatch.setattr(agent_main, "_last_rollup_run", None)

    agent_main._daily_maintenance()

    con = sqlite3.connect(str(db_file))
    rolled = [r[0] for r in con.execute("SELECT date_lima FROM daily_global_rollups ORDER BY 1").fetchall()]
    raw = [r[0] for r in con.execute("SELECT DISTINCT substr(timestamp_lima,1,10) FROM monitoring_cycles ORDER BY 1").fetchall()]
    con.close()

    assert rolled == ["2026-01-01", "2026-06-05"]
    assert raw == ["2026-06-05"]

    # Same-day second call is a no-op
    agent_main._daily_maintenance()
    con = sqlite3.connect(str(db_file))
    assert con.execute("SELECT COUNT(*) FROM daily_global_rollups").fetchone()[0] == 2
    con.close()

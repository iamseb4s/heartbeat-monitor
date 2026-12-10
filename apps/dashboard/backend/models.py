from sqlalchemy import Column, Integer, Float, String, Boolean, ForeignKey, Index
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()

class MonitoringCycle(Base):
    __tablename__ = "monitoring_cycles"

    id = Column(String, primary_key=True)
    timestamp_lima = Column(String, nullable=False, index=True)
    cpu_percent = Column(Float, nullable=False)
    ram_percent = Column(Float, nullable=False)
    ram_used_mb = Column(Float, nullable=False)
    disk_percent = Column(Float, nullable=False)
    uptime_seconds = Column(Float)
    container_count = Column(Integer, nullable=False)
    internet_status = Column(Boolean, nullable=False)
    ping_ms = Column(Float)
    worker_status = Column(Integer)
    cycle_duration_ms = Column(Integer)

    # Relationship to service checks
    service_checks = relationship("ServiceCheck", back_populates="cycle", cascade="all, delete-orphan")

    # Composite index for faster range filtering + JOINs
    __table_args__ = (
        Index('idx_cycles_ts_id', 'timestamp_lima', 'id'),
    )

class ServiceCheck(Base):
    __tablename__ = "service_checks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cycle_id = Column(String, ForeignKey("monitoring_cycles.id"), nullable=False, index=True)
    service_name = Column(String, nullable=False, index=True)
    service_url = Column(String)
    status = Column(String, nullable=False)
    status_code = Column(Integer)
    latency_ms = Column(Float)
    error_message = Column(String)

    # Back-relationship to the cycle
    cycle = relationship("MonitoringCycle", back_populates="service_checks")

    # Composite index to cover typical analytics queries
    __table_args__ = (
        Index('idx_svc_cycle_lat', 'cycle_id', 'service_name', 'latency_ms'),
    )

class DailyServiceRollup(Base):
    """Pre-aggregated per-day per-service stats (survives raw retention purges)."""
    __tablename__ = "daily_service_rollups"

    date_lima = Column(String, primary_key=True)
    service_name = Column(String, primary_key=True)
    checks = Column(Integer, nullable=False)
    healthy = Column(Integer, nullable=False, default=0)
    down = Column(Integer, nullable=False, default=0)
    error = Column(Integer, nullable=False, default=0)
    timeout = Column(Integer, nullable=False, default=0)
    unknown = Column(Integer, nullable=False, default=0)
    uptime_pct = Column(Float, nullable=False, default=0)
    lat_count = Column(Integer, nullable=False, default=0)
    lat_avg = Column(Float)
    lat_min = Column(Float)
    lat_max = Column(Float)
    lat_jitter = Column(Float)
    lat_percentiles_json = Column(String)

class DailyGlobalRollup(Base):
    """Pre-aggregated per-day host stats (survives raw retention purges)."""
    __tablename__ = "daily_global_rollups"

    date_lima = Column(String, primary_key=True)
    cycles = Column(Integer, nullable=False)
    net_uptime_pct = Column(Float, nullable=False, default=0)
    net_ok = Column(Integer, nullable=False, default=0)
    net_fail = Column(Integer, nullable=False, default=0)
    worker_uptime_pct = Column(Float, nullable=False, default=0)
    worker_dist_json = Column(String)
    cpu_avg = Column(Float)
    cpu_min = Column(Float)
    cpu_max = Column(Float)
    cpu_jitter = Column(Float)
    cpu_percentiles_json = Column(String)
    ram_avg = Column(Float)
    ram_min = Column(Float)
    ram_max = Column(Float)
    disk_avg = Column(Float)
    disk_min = Column(Float)
    disk_max = Column(Float)
    ping_avg = Column(Float)
    ping_min = Column(Float)
    ping_max = Column(Float)
    ping_jitter = Column(Float)
    ping_percentiles_json = Column(String)
    cycle_avg = Column(Float)
    cycle_min = Column(Float)
    cycle_max = Column(Float)
    cycle_jitter = Column(Float)
    cycle_percentiles_json = Column(String)

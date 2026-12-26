"""Standalone single-instance CLI runner for workload-aware ticket dispatch."""

import time

from src.batch.batch_assigner import run_batch_ticket_assignment
from src.batch.sla_monitor import run_sla_check
from src.config.config import settings


def main() -> None:
    interval = settings.batch_interval_seconds
    print(f"Starting standalone batch assigner & SLA monitor (interval={interval}s)...")
    while True:
        run_batch_ticket_assignment()
        run_sla_check()
        time.sleep(interval)


if __name__ == "__main__":
    main()
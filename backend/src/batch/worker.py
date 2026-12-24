"""Standalone single-instance CLI runner for workload-aware ticket dispatch."""

import time

from src.batch.batch_assigner import run_batch_ticket_assignment
from src.config.config import settings


def main() -> None:
    interval = settings.batch_interval_seconds
    print(f"Starting standalone batch assigner (interval={interval}s)...")
    while True:
        run_batch_ticket_assignment()
        time.sleep(interval)


if __name__ == "__main__":
    main()
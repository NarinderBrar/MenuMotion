"""Pipeline heartbeat and bounded expired-job sweep."""

import logging
import os
import signal
import threading
from types import FrameType

import psycopg

from menumotion_pipeline.queue import Queue

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()

    def shutdown(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    database_url = os.environ["DATABASE_URL"]
    queue = Queue(database_url)
    logger.info("Pipeline online; sweeping expired jobs every five seconds")
    while not stop.is_set():
        with psycopg.connect(database_url, connect_timeout=3) as connection:
            connection.execute(
                "INSERT INTO worker_heartbeats (worker_id) VALUES ('pipeline-local') "
                "ON CONFLICT (worker_id) DO UPDATE SET updated_at = now()"
            )
        try:
            queue.sweep()
        except psycopg.Error:
            logger.exception("Job sweep failed; will retry")
        stop.wait(5)
    with psycopg.connect(database_url, connect_timeout=3) as connection:
        connection.execute("DELETE FROM worker_heartbeats WHERE worker_id = 'pipeline-local'")


if __name__ == "__main__":
    main()

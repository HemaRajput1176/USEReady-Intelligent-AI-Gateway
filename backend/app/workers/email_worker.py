"""Standalone CLI entrypoint for running the Phase 15 transactional email delivery worker."""

import asyncio
import logging
import signal
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.redis import close_redis_client, init_redis_client
from app.db.session import dispose_db_engine, init_db_engine
from app.services.email_service import EmailDeliveryWorker

logger = logging.getLogger("gateway.email.worker_cli")


async def _run_worker() -> None:
    settings = get_settings()
    settings.validate_production_security()
    configure_logging(settings.log_level)

    init_db_engine(settings)
    init_redis_client(settings)

    worker = EmailDeliveryWorker(settings=settings, worker_id="email-worker-standalone")
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass

    worker.start()
    logger.info("Standalone email delivery worker initialized")
    try:
        await stop_event.wait()
    finally:
        await worker.stop()
        await close_redis_client()
        await dispose_db_engine()


def main() -> int:
    try:
        asyncio.run(_run_worker())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())

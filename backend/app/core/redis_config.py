import redis
import os
from rq import Queue
import logging

logger = logging.getLogger(__name__)


class RedisManager:
    def __init__(self):
        self.host = os.getenv("REDIS_HOST", "localhost")
        self.port = int(os.getenv("REDIS_PORT", "6379"))
        self.db = int(os.getenv("REDIS_DB", "0"))
        self._connection = None
        self._queue = None

    @property
    def connection(self):
        if self._connection is None:
            try:
                self._connection = redis.Redis(
                    host=self.host,
                    port=self.port,
                    db=self.db,
                    decode_responses=True,
                )
                # Test connection
                self._connection.ping()
                logger.info(f"✓ Redis connected at {self.host}:{self.port}")
            except redis.ConnectionError as e:
                logger.error(f"✗ Redis connection failed: {e}")
                raise
        return self._connection

    @property
    def queue(self):
        if self._queue is None:
            self._queue = Queue(connection=self.connection, default_timeout=1800)
        return self._queue

    def is_healthy(self) -> bool:
        try:
            return self.connection.ping()
        except Exception:
            return False


# Global instance
redis_manager = RedisManager()
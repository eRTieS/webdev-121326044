"""Whether the app can do its work: it needs a database that answers."""
import logging
from typing import Callable

logger = logging.getLogger(__name__)


class HealthService:
    def __init__(self, check_database: Callable[[], None]):
        self.check_database = check_database

    def database_is_up(self) -> bool:
        try:
            self.check_database()
        except Exception:
            logger.exception("Health check: the database query failed")
            return False
        return True

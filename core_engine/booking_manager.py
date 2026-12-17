"""core_engine/booking_manager.py - compatibility facade for lead bookings.

Delegates to :class:`convai.services.bookings.BookingService` and the shared
PostgreSQL repository. Booking codes use a CSPRNG and creation is idempotent
per thread; payment confirmation is still required before a booking moves from
``pending_deposit`` to ``confirmed``.
"""
from __future__ import annotations

import logging
import os

from convai.db.database import DirectAsyncDatabase
from convai.db.repositories import PostgresBookingRepository
from convai.errors import ConfigurationError
from convai.services.bookings import BookingService, generate_booking_code

logger = logging.getLogger(__name__)

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")

__all__ = ["POSTGRES_DB_URL", "create_booking", "generate_booking_code"]


def _booking_service() -> BookingService:
    dsn = POSTGRES_DB_URL
    if not dsn:
        raise ConfigurationError("POSTGRES_DB_URL is required for booking operations")
    return BookingService(
        PostgresBookingRepository(DirectAsyncDatabase(dsn)),
        code_generator=generate_booking_code,
    )


async def create_booking(thread_id: str, lead: dict) -> str:
    """Create (or return the existing) pending-deposit booking for a thread."""
    try:
        record = await _booking_service().create_booking(str(thread_id), lead or {})
        logger.info("Booking %s ready for thread %s", record.booking_id, thread_id)
        return record.booking_id
    except Exception as exc:
        logger.exception("Booking persistence failed for thread %s", thread_id)
        raise RuntimeError("Booking could not be persisted") from exc

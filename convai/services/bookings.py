"""Booking service: collision-safe booking codes and payment-confirmed status."""
from __future__ import annotations

import secrets
from collections.abc import Callable

from convai.domain.models import BookingRecord
from convai.errors import ConflictError
from convai.services.ports import BookingRepository


def generate_booking_code() -> str:
    """Generate an ``MK-####`` booking code using a CSPRNG."""
    return f"MK-{secrets.randbelow(10_000):04d}"


class BookingService:
    def __init__(
        self,
        repository: BookingRepository,
        *,
        code_generator: Callable[[], str] | None = None,
        max_code_attempts: int = 25,
    ) -> None:
        self._repo = repository
        self._generate_code = code_generator or generate_booking_code
        self._max_code_attempts = max(1, max_code_attempts)

    async def create_booking(self, thread_id: str, lead: dict) -> BookingRecord:
        """Create a pending-deposit booking idempotently for a thread.

        If the thread already has a booking, it is returned without creating a
        duplicate. Booking codes are retried on unique-constraint conflicts.
        """
        thread_id = str(thread_id)
        existing = await self._repo.get_by_thread(thread_id)
        if existing is not None:
            return existing
        lead = lead or {}
        for _ in range(self._max_code_attempts):
            code = self._generate_code()
            record = BookingRecord(
                booking_id=code,
                thread_id=thread_id,
                customer_name=str(lead.get("name") or "عميل الأكاديمية"),
                target_language=str(lead.get("target_language") or "غير محدد"),
                preferred_slot=str(lead.get("preferred_slot") or "غير محدد"),
            )
            try:
                return await self._repo.add(record)
            except ConflictError:
                continue
        raise ConflictError(
            "Unable to allocate a unique booking code after repeated attempts"
        )

    async def create_booking_code(self, thread_id: str, lead: dict) -> str:
        booking = await self.create_booking(thread_id, lead)
        return booking.booking_id

    async def mark_deposit_verified(self, booking_id: str) -> BookingRecord | None:
        """Mark a booking paid. Call only from verified receipt paths."""
        if not booking_id or booking_id in {"N/A", "VOICE-TEST"}:
            return None
        booking = await self._repo.get(booking_id)
        if booking is None:
            return None
        updated = booking.model_copy(
            update={"payment_status": "verified", "status": "confirmed"}
        )
        return await self._repo.update(updated)


__all__ = ["BookingService", "generate_booking_code"]

"""Layer 3 external calendar interface. Real Google/Outlook/iCal sync is a later phase."""

from datetime import datetime
from typing import Protocol

from core.models import Company, Worker


class ExternalCalendarBusyProvider(Protocol):
    def get_busy_intervals(
        self, company: Company, worker: Worker | None, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]: ...

    def push_event(self, appointment) -> str | None: ...

    def delete_event(self, appointment) -> None: ...


class NullCalendarProvider:
    def get_busy_intervals(self, company, worker, start, end):
        return []

    def push_event(self, appointment):
        return None

    def delete_event(self, appointment):
        return None


def get_calendar_provider(company: Company) -> ExternalCalendarBusyProvider:
    return NullCalendarProvider()

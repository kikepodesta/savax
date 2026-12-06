from datetime import date, datetime
from uuid import UUID

from ninja import Schema


class ServiceOut(Schema):
    id: UUID
    name: str
    description: str
    duration_mins: int
    price_amount: int
    currency: str
    payment_policy: str
    deposit_amount: int
    allowed_modalities: list[str]


class SlotOut(Schema):
    start_at: datetime
    end_at: datetime
    worker_id: UUID


class BookingIn(Schema):
    service_id: UUID
    start_at: datetime
    client_name: str
    client_phone: str
    client_email: str | None = None
    worker_id: UUID | None = None
    modality: str = "IN_PERSON"
    client_notes: str = ""
    gdpr_consent: bool = False
    accepted_documents: list[UUID] = []


class LegalDocumentOut(Schema):
    id: UUID
    kind: str
    version: str
    title: str
    content_hash: str
    url: str


class BookingOut(Schema):
    appointment_id: UUID
    status: str
    start_at: datetime
    end_at: datetime
    hold_expires_at: datetime | None
    payment_policy: str
    amount_due: int
    manage_url: str
    pay_url: str | None


class WaitlistIn(Schema):
    service_id: UUID
    desired_date: date
    time_range: str = "ANY"
    client_name: str
    client_phone: str
    client_email: str | None = None


class WaitlistOut(Schema):
    id: UUID
    status: str


class AppointmentOut(Schema):
    id: UUID
    start_at: datetime
    end_at: datetime
    status: str
    service_id: UUID
    worker_id: UUID | None
    client_id: UUID
    booking_channel: str
    price_snapshot: int


class ErrorOut(Schema):
    detail: str

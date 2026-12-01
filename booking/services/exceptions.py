from django.utils.translation import gettext_lazy as _


class BookingError(Exception):
    """Base class for domain errors raised by booking services."""

    default_message = _("No se pudo completar la operación.")

    def __init__(self, message: str | None = None):
        super().__init__(message or self.default_message)


class SlotUnavailableError(BookingError):
    default_message = _("El horario seleccionado ya no está disponible.")


class InvalidBookingRequestError(BookingError):
    default_message = _("Solicitud de reserva no válida.")


class InvalidPhoneError(InvalidBookingRequestError):
    default_message = _("El teléfono no es válido.")


class PaymentsNotEnabledError(BookingError):
    default_message = _("Este negocio aún no tiene activados los pagos online.")


class PackageNotRedeemableError(BookingError):
    default_message = _("El bono no es válido para este servicio.")


class CancellationNotAllowedError(BookingError):
    default_message = _("Esta cita ya no puede modificarse.")


class WaiverRequiredError(BookingError):
    default_message = _("Debes aceptar la política de cancelación y la renuncia al derecho de desistimiento.")


class DisclaimerRequiredError(BookingError):
    default_message = _("Debes aceptar el aviso legal del servicio.")


class HoldExpiredError(BookingError):
    default_message = _("La reserva temporal ha expirado.")


class PaymentProviderError(BookingError):
    default_message = _("Error con el proveedor de pagos.")

class BookingError(Exception):
    """Base class for domain errors raised by booking services."""

    default_message = "No se pudo completar la operación."

    def __init__(self, message: str | None = None):
        super().__init__(message or self.default_message)


class SlotUnavailableError(BookingError):
    default_message = "El horario seleccionado ya no está disponible."


class InvalidBookingRequestError(BookingError):
    default_message = "Solicitud de reserva no válida."


class InvalidPhoneError(InvalidBookingRequestError):
    default_message = "El teléfono no es válido."


class PaymentsNotEnabledError(BookingError):
    default_message = "Este negocio aún no tiene activados los pagos online."


class PackageNotRedeemableError(BookingError):
    default_message = "El bono no es válido para este servicio."


class CancellationNotAllowedError(BookingError):
    default_message = "Esta cita ya no puede modificarse."


class WaiverRequiredError(BookingError):
    default_message = "Debes aceptar la política de cancelación y la renuncia al derecho de desistimiento."


class DisclaimerRequiredError(BookingError):
    default_message = "Debes aceptar el aviso legal del servicio."


class HoldExpiredError(BookingError):
    default_message = "La reserva temporal ha expirado."


class PaymentProviderError(BookingError):
    default_message = "Error con el proveedor de pagos."

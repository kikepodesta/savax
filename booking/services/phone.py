import phonenumbers

from .exceptions import InvalidPhoneError


def normalize_phone(raw: str, default_region: str = "ES") -> str:
    try:
        parsed = phonenumbers.parse((raw or "").strip(), default_region)
    except phonenumbers.NumberParseException as exc:
        raise InvalidPhoneError() from exc
    if not phonenumbers.is_valid_number(parsed):
        raise InvalidPhoneError()
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)

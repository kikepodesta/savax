import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models


def _fernet() -> Fernet:
    key = settings.FIELD_ENCRYPTION_KEY
    if not key:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is required to read/write encrypted fields")
    return Fernet(key.encode() if isinstance(key, str) else key)


class EncryptedJSONField(models.TextField):
    """JSON value encrypted at rest with Fernet (FIELD_ENCRYPTION_KEY)."""

    def get_prep_value(self, value):
        if value is None:
            return None
        token = _fernet().encrypt(json.dumps(value, separators=(",", ":")).encode())
        return token.decode()

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        try:
            return json.loads(_fernet().decrypt(value.encode()))
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt EncryptedJSONField value") from exc

    def to_python(self, value):
        if value is None or isinstance(value, (dict, list)):
            return value
        try:
            return json.loads(_fernet().decrypt(value.encode()))
        except (InvalidToken, AttributeError):
            return json.loads(value)

"""
Pluggable at-rest encoding for the ``password`` field on :class:`RedisServer`.

Opt-in: with no ``REDISBOARD_PASSWORD_ENCODER`` setting, stored values are left
untouched (historical behaviour). Set the setting to a subclass of
:class:`BasePasswordEncoder` to enable encoding on save.

Encoded values use the ``<algo>$<payload>`` layout (inspired by Django's auth
hashers). Values without a known prefix are treated as legacy plaintext on
read, so enabling an encoder never invalidates rows that were written before.

Security note: this is obfuscation against a read-only database leak, not a
defence against a compromised application process. If an attacker has access
to ``SECRET_KEY``, they can decrypt. Documented on purpose.
"""

import base64
from functools import cache
from typing import Optional

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

SEPARATOR = '$'
SETTING_NAME = 'REDISBOARD_PASSWORD_ENCODER'


class BasePasswordEncoder:
    prefix: str = ''

    def encode(self, value: str) -> str:
        raise NotImplementedError

    def decode(self, payload: str) -> str:
        raise NotImplementedError

    def wrap(self, value: str) -> str:
        if value is None or value == '':
            return value
        return f'{self.prefix}{SEPARATOR}{self.encode(value)}'


class PlaintextEncoder(BasePasswordEncoder):
    prefix = 'plaintext'

    def encode(self, value: str) -> str:
        return value

    def decode(self, payload: str) -> str:
        return payload


class FernetEncoder(BasePasswordEncoder):
    prefix = 'fernet'

    def _fernet(self):
        try:
            from cryptography.fernet import Fernet  # noqa: PLC0415
            from cryptography.hazmat.primitives import hashes  # noqa: PLC0415
            from cryptography.hazmat.primitives.kdf.hkdf import HKDF  # noqa: PLC0415
        except ImportError as exc:
            raise ImproperlyConfigured(
                "FernetEncoder requires the 'cryptography' package. "
                "Install django-redisboard with the 'crypto' extra: "
                "pip install 'django-redisboard[crypto]'."
            ) from exc

        secret = settings.SECRET_KEY
        if not secret:
            raise ImproperlyConfigured('FernetEncoder requires settings.SECRET_KEY to be set.')
        material = secret.encode('utf-8') if isinstance(secret, str) else bytes(secret)
        key = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b'redisboard-password-encoder-v1',
            info=b'fernet-key',
        ).derive(material)
        return Fernet(base64.urlsafe_b64encode(key))

    def encode(self, value: str) -> str:
        token = self._fernet().encrypt(value.encode('utf-8'))
        return token.decode('ascii')

    def decode(self, payload: str) -> str:
        plaintext = self._fernet().decrypt(payload.encode('ascii'))
        return plaintext.decode('utf-8')


@cache
def _encoder_registry() -> dict:
    registry = {}
    for cls in (PlaintextEncoder, FernetEncoder):
        registry[cls.prefix] = cls()
    return registry


def get_encoder() -> Optional[BasePasswordEncoder]:
    """Return the encoder configured via ``REDISBOARD_PASSWORD_ENCODER``, or ``None`` if unset."""
    dotted = getattr(settings, SETTING_NAME, None)
    if not dotted:
        return None
    cls = import_string(dotted)
    if not issubclass(cls, BasePasswordEncoder):
        raise ImproperlyConfigured(f'{SETTING_NAME} {dotted!r} must subclass BasePasswordEncoder.')
    return cls()


def encode_password(value, encoder: Optional[BasePasswordEncoder] = None) -> str:
    """Wrap a raw password with the configured (or given) encoder. No-op if unset and no encoder is passed."""
    if value is None or value == '':
        return value
    if _split(value) is not None:
        return value
    if encoder is None:
        encoder = get_encoder()
    if encoder is None:
        return value
    return encoder.wrap(value)


def decode_password(value) -> str:
    """Return the raw password from a stored (possibly legacy-plaintext) value."""
    if value is None or value == '':
        return value
    split = _split(value)
    if split is None:
        return value
    prefix, payload = split
    return _encoder_registry()[prefix].decode(payload)


def _split(value: str):
    if SEPARATOR not in value:
        return None
    prefix, _, payload = value.partition(SEPARATOR)
    if prefix not in _encoder_registry():
        return None
    return prefix, payload

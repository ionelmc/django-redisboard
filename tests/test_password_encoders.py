import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test.utils import override_settings

from redisboard import encoders as encoders_module
from redisboard.encoders import FernetEncoder
from redisboard.encoders import PlaintextEncoder
from redisboard.encoders import decode_password
from redisboard.encoders import encode_password
from redisboard.encoders import get_encoder
from redisboard.models import RedisServer

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset_encoder_cache():
    encoders_module._encoder_registry.cache_clear()
    yield
    encoders_module._encoder_registry.cache_clear()


def _seed_legacy_password(url, raw_value):
    server = RedisServer.objects.create(url=url, password='placeholder')
    RedisServer.objects.filter(pk=server.pk).update(password=raw_value)
    server.refresh_from_db()
    return server


def test_plaintext_roundtrip():
    encoder = PlaintextEncoder()
    wrapped = encoder.wrap('hunter2')
    assert wrapped == 'plaintext$hunter2'
    assert decode_password(wrapped) == 'hunter2'


def test_fernet_roundtrip():
    encoder = FernetEncoder()
    wrapped = encoder.wrap('hunter2')
    assert wrapped.startswith('fernet$')
    assert wrapped != 'hunter2'
    assert decode_password(wrapped) == 'hunter2'


def test_fernet_ciphertext_is_nondeterministic():
    encoder = FernetEncoder()
    assert encoder.wrap('hunter2') != encoder.wrap('hunter2')


def test_legacy_plaintext_is_returned_as_is():
    assert decode_password('legacy-plain-password') == 'legacy-plain-password'


def test_empty_values_pass_through():
    assert encode_password(None) is None
    assert encode_password('') == ''
    assert decode_password(None) is None
    assert decode_password('') == ''


def test_encode_password_skips_already_encoded():
    wrapped = encode_password('hunter2', PlaintextEncoder())
    assert encode_password(wrapped, PlaintextEncoder()) == wrapped


def test_get_encoder_default_is_none():
    assert get_encoder() is None


@override_settings(REDISBOARD_PASSWORD_ENCODER='redisboard.encoders.PlaintextEncoder')
def test_get_encoder_honours_explicit_plaintext():
    assert isinstance(get_encoder(), PlaintextEncoder)


@override_settings(REDISBOARD_PASSWORD_ENCODER='redisboard.encoders.FernetEncoder')
def test_get_encoder_honours_setting():
    assert isinstance(get_encoder(), FernetEncoder)


def test_unknown_prefix_treated_as_legacy_plaintext():
    legacy = 'bcrypt$whatever'
    assert decode_password(legacy) == legacy


@override_settings(REDISBOARD_PASSWORD_ENCODER='redisboard.encoders.FernetEncoder')
def test_model_save_encodes_with_fernet():
    server = RedisServer.objects.create(url='redis://localhost:6379/0', password='hunter2')
    server.refresh_from_db()
    assert server.password.startswith('fernet$')
    assert server.decoded_password == 'hunter2'


def test_model_save_leaves_password_untouched_by_default():
    server = RedisServer.objects.create(url='redis://localhost:6379/0', password='hunter2')
    server.refresh_from_db()
    assert server.password == 'hunter2'
    assert server.decoded_password == 'hunter2'


@override_settings(REDISBOARD_PASSWORD_ENCODER='redisboard.encoders.FernetEncoder')
def test_model_save_is_idempotent_for_already_encoded():
    server = RedisServer.objects.create(url='redis://localhost:6379/0', password='hunter2')
    stored = server.password
    server.label = 'renamed'
    server.save()
    server.refresh_from_db()
    assert server.password == stored


def test_model_legacy_plaintext_is_usable():
    server = _seed_legacy_password('redis://localhost:6379/0', 'legacy-pass')
    assert server.decoded_password == 'legacy-pass'


@override_settings(REDISBOARD_PASSWORD_ENCODER='redisboard.encoders.FernetEncoder')
def test_reencode_command_migrates_legacy_values():
    server = _seed_legacy_password('redis://localhost:6379/0', 'legacy-pass')
    call_command('redisboard_reencode_passwords')
    server.refresh_from_db()
    assert server.password.startswith('fernet$')
    assert server.decoded_password == 'legacy-pass'


@override_settings(REDISBOARD_PASSWORD_ENCODER='redisboard.encoders.FernetEncoder')
def test_reencode_command_dry_run_does_not_write():
    server = _seed_legacy_password('redis://localhost:6379/0', 'legacy-pass')
    call_command('redisboard_reencode_passwords', '--dry-run')
    server.refresh_from_db()
    assert server.password == 'legacy-pass'


def test_reencode_command_errors_without_configured_encoder():
    with pytest.raises(CommandError, match='REDISBOARD_PASSWORD_ENCODER'):
        call_command('redisboard_reencode_passwords')

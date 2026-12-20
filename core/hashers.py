import secrets
import time
from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib.auth.hashers import (
    Argon2PasswordHasher, PBKDF2PasswordHasher, check_password, make_password,
)
from django.core.checks import Error, Tags, register


_password_times = ContextVar('password_times', default=None)


@contextmanager
def measure_password_work():
    """Only collect durations during this login, even with concurrent requests."""
    durations = {}
    token = _password_times.set(durations)
    try:
        yield durations
    finally:
        _password_times.reset(token)


@contextmanager
def _measure(phase):
    durations = _password_times.get()
    if durations is None:
        yield
        return
    start = time.perf_counter()
    try:
        yield
    finally:
        durations[phase] = durations.get(phase, 0) + time.perf_counter() - start


class _TimedVerification:
    def verify(self, password, encoded):
        with _measure('verify'):
            return super().verify(password, encoded)


class LegacyPBKDF2PasswordHasher(_TimedVerification, PBKDF2PasswordHasher):
    """Preserve Django's existing algorithm, including its upgrade behavior."""


class SiteArgon2PasswordHasher(_TimedVerification, Argon2PasswordHasher):
    """Use Argon2id with a bounded memory budget and one lane per web request."""

    memory_cost = 48 * 1024  # KiB
    time_cost = 2
    parallelism = 1

    def encode(self, password, salt):
        with _measure('encode'):
            return super().encode(password, salt)


@register(Tags.security, deploy=True)
def check_password_backend(app_configs, **kwargs):
    """Catch missing native libraries before switching web workers to the new code."""
    try:
        probe = secrets.token_urlsafe(24)
        encoded = make_password(probe)
        if encoded.startswith('argon2$argon2id$') and check_password(probe, encoded):
            return []
    except Exception as exc:
        # No library exception details or sensitive values in deploy output.
        reason = type(exc).__name__
    else:
        reason = 'unexpected algorithm or verification failure'
    return [Error(
        f'Argon2id password check failed ({reason}).',
        hint='Install requirements in the web app virtualenv and rerun check --deploy before reloading.',
        id='core.E014',
    )]

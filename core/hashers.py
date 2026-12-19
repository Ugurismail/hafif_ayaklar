import secrets

from django.contrib.auth.hashers import Argon2PasswordHasher, check_password, make_password
from django.core.checks import Error, Tags, register


class SiteArgon2PasswordHasher(Argon2PasswordHasher):
    """Use Argon2id with a bounded memory budget and one lane per web request."""

    memory_cost = 48 * 1024  # KiB
    time_cost = 2
    parallelism = 1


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

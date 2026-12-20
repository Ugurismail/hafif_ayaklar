from unittest.mock import patch

from django.conf import global_settings
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.hashers import check_password, get_hashers, identify_hasher, make_password
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from core.hashers import check_password_backend


class PasswordUpgradeTests(TestCase):
    password = "synthetic-login-test-456"

    def setUp(self):
        self.old = make_password(self.password, hasher="pbkdf2_sha256")
        self.user = User.objects.create(username="login-upgrade", password=self.old)

    def submit(self, password, *, admin=False):
        return self.client.post(reverse("admin:login" if admin else "login"), {
            "username": self.user.username, "password": password,
        })

    @patch('core.middleware.SLOW_LOGIN_MS', 0)
    def test_legacy_upgrades_once_and_session_is_valid(self):
        for attempt in range(2):
            with self.assertLogs('core.middleware', level='INFO') as logs:
                response = self.submit(self.password)
            line = next(line for line in logs.output if 'Slow login app=' in line)
            self.assertEqual(line.count('login-verify;dur='), 1)
            self.assertEqual(line.count('login-encode;dur='), int(attempt == 0))
            for metric in ('login-verify', 'login-encode'):
                self.assertNotIn(metric, response['Server-Timing'])
            for private in (self.password, self.user.username, self.old):
                self.assertNotIn(private, line)
            self.assertEqual(response.status_code, 302)
            self.assertIn("login-auth;dur=", response["Server-Timing"])
            self.user.refresh_from_db()
            if not attempt:
                upgraded = self.user.password
                self.assertTrue(upgraded.startswith("argon2$argon2id$"))
                self.assertFalse(identify_hasher(upgraded).must_update(upgraded))
            else:
                self.assertEqual(self.user.password, upgraded)
            self.assertEqual(self.client.session[SESSION_KEY], str(self.user.pk))
            self.assertTrue(self.client.get(reverse("user_homepage")).wsgi_request.user.is_authenticated)
            self.client.logout()

    def test_unsuccessful_attempt_does_not_migrate_or_start_session(self):
        self.assertEqual(self.submit("invalid").status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, self.old)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_admin_uses_the_same_upgrade_path(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        self.assertEqual(self.submit(self.password, admin=True).status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.password.startswith("argon2$argon2id$"))

    def test_new_password_and_previous_django_configuration_are_compatible(self):
        algorithms = [h.algorithm for h in get_hashers()]
        self.assertEqual(algorithms[0], "argon2")
        new = make_password(self.password)
        self.assertTrue(new.startswith("argon2$argon2id$"))
        self.assertFalse(check_password("invalid", new))
        with override_settings(PASSWORD_HASHERS=global_settings.PASSWORD_HASHERS):
            self.assertCountEqual([h.algorithm for h in get_hashers()], algorithms)
            self.assertTrue(check_password(self.password, new))

    def test_deploy_check_requires_a_working_native_backend(self):
        self.assertEqual(check_password_backend(None), [])
        with patch('core.hashers.make_password', side_effect=ImportError('private-detail')):
            errors = check_password_backend(None)
        self.assertEqual([error.id for error in errors], ['core.E014'])
        self.assertNotIn('private-detail', str(errors[0]))

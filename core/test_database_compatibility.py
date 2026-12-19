from importlib import import_module
import json
import os
from subprocess import run
import sys
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase, TestCase

from .models import Question


class DatabaseOptionsTests(SimpleTestCase):
    def options(self, url):
        result = run(
            [sys.executable, '-c', 'import json; from hafifayaklar import settings as s; '
             'print(json.dumps(s.DATABASES["default"].get("OPTIONS", {})))'],
            capture_output=True, text=True, check=True,
            env=dict(os.environ, DJANGO_ENV='local', DATABASE_URL=url),
        )
        return json.loads(result.stdout)

    def test_strict_mode_is_session_scoped_and_mysql_only(self):
        command = self.options('mysql://localhost/example')['init_command']
        self.assertIn('STRICT_TRANS_TABLES', command)
        self.assertIn('@@SESSION.sql_mode', command)
        self.assertNotIn('init_command', self.options('sqlite:///:memory:'))
        self.assertEqual(self.options('mysql://localhost/example?init_command=custom')['init_command'], 'custom')


class QuestionAddressTests(TestCase):
    def test_existing_urls_are_kept_and_generated_duplicates_fit(self):
        user = User.objects.create_user(username='slug-test')
        a = Question.objects.create(question_text='a' * 255, user=user)
        b = Question.objects.create(question_text='a' * 255, user=user)
        self.assertEqual(a.slug, 'a' * 250)
        self.assertEqual(b.slug, a.slug + '-1')
        self.assertEqual(Question._meta.get_field('slug').max_length, 255)

    def test_guard_stops_before_changing_an_oversized_url(self):
        if connection.vendor != 'sqlite':
            self.skipTest('Requires SQLite to emulate a pre-migration 300 character column.')
        guard = import_module('core.migrations.0074_question_slug_length').check_existing_slugs
        editor = SimpleNamespace(connection=connection)
        user = User.objects.create_user(username='old-link')
        question = Question.objects.create(question_text='old', slug='ş' * 255, user=user)
        guard(apps, editor)
        Question.objects.filter(pk=question.pk).update(slug='ş' * 256)
        with self.assertRaisesRegex(RuntimeError, '255'):
            guard(apps, editor)
        question.refresh_from_db()
        self.assertEqual(question.slug, 'ş' * 256)

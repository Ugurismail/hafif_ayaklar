import os
from subprocess import run
import sys

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .models import Answer, LoginRateLimitBucket, Question


class ReleaseSettingsTests(SimpleTestCase):
    def production(self, key, database="sqlite:///:memory:"):
        env = dict(os.environ, DJANGO_ENV='production', DJANGO_DEBUG='true', DJANGO_SECRET_KEY=key,
                   DATABASE_URL=database)
        return run([sys.executable, '-c',
                    'from hafifayaklar import settings as s; print(s.DEBUG, s.SESSION_COOKIE_SECURE)'],
                   capture_output=True, text=True, env=env)

    def test_production_never_uses_stub_secrets_or_debug(self):
        for key in ('', 'your-secret-key-here', 'django-insecure-' + 'abc0123456'*6):
            result = self.production(key)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('ImproperlyConfigured', result.stderr)
        result = self.production('test-only-security-key-0123456789-abcdefghijklmnopqrstuvwxyz')
        self.assertEqual(result.stdout.strip(), 'False True')
        missing = self.production('test-only-security-key-0123456789-abcdefghijklmnopqrstuvwxyz', database='')
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn('DATABASE_URL', missing.stderr)


class ReleaseSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username='writer')
        topic = Question.objects.create(user=cls.owner, question_text='Başlık')
        cls.entry = Answer.objects.create(user=cls.owner, question=topic, answer_text='Yanıt')

    @override_settings(IS_HOSTED=True, LOGIN_RATE_LIMIT_PROXY_VERIFIED=False,
                       LOGIN_CLIENT_IP_SOURCE='pythonanywhere')
    def test_unverified_proxy_does_not_lock_everyone_out(self):
        response = self.client.post(reverse('login'), {'username': '', 'password': ''})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(LoginRateLimitBucket.objects.exists())

    def test_entry_actions_return_only_to_same_site(self):
        self.client.force_login(self.owner)
        url = reverse('delete_answer', args=[self.entry.pk])
        for target in ('https://other.invalid/', '//other.invalid/', 'http://testserver/'):
            self.assertEqual(self.client.get(url, {'next': target}, secure=True)['Location'], '/')
            for name, args in [('pin_entry', [self.entry.pk]), ('unpin_entry', [])]:
                response = self.client.post(reverse(name, args=args), HTTP_REFERER=target, secure=True)
                self.assertEqual(response['Location'], '/')
        self.assertEqual(self.client.get(url, {'next': '/kenarda/?page=2'})['Location'], '/kenarda/?page=2')

    def test_library_rejects_active_content_and_invalid_pdf(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .forms import LibraryFileForm

        for name in ['sayfa.HTML', 'resim.svg', 'sayfa.js', 'metin.pdf', 'dosya.pdf.html']:
            form = LibraryFileForm({'title': 'Dosya'}, {'file': SimpleUploadedFile(name, b'plain text')})
            self.assertIn('file', form.errors)
        for name, data in [('notlar.txt', b'notes'), ('kitap.PDF', b'%PDF-1.7\n')]:
            form = LibraryFileForm({'title': 'Dosya'}, {'file': SimpleUploadedFile(name, data)})
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data['file'].read(), data)

    def test_editor_rejects_mismatched_image_format_before_storage(self):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        self.client.force_login(self.owner)
        data = BytesIO()
        Image.new('RGB', (4, 4)).save(data, 'PNG')
        image = SimpleUploadedFile('wrong.jpg', data.getvalue(), content_type='image/jpeg')
        self.assertEqual(self.client.post(reverse('upload_editor_image'), {'image': image}).status_code, 400)

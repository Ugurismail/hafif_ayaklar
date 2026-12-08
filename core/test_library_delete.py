import re
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import LibraryFile


@override_settings(CSRF_COOKIE_HTTPONLY=True)
class LibraryDeleteTests(TestCase):
    def setUp(self):
        self.media = TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.owner = User.objects.create_user(username='file-owner')
        self.other = User.objects.create_user(username='file-other')
        self.file = LibraryFile.objects.create(
            title='Disposable test file', uploaded_by=self.owner,
            file=SimpleUploadedFile('test.txt', b'test content'),
        )
        self.name = self.file.file.name
        self.storage = self.file.file.storage
        self.url = reverse('file_library_delete', args=[self.file.pk])
        self.client = Client(enforce_csrf_checks=True)

    def page_token(self, user):
        self.client.force_login(user)
        page = self.client.get(reverse('file_library'))
        self.assertTrue(self.client.cookies['csrftoken']['httponly'])
        return re.search(r'<meta name="csrf-token" content="([^"]+)"', page.content.decode())[1]

    def test_owner_can_delete_with_page_token_and_httponly_cookie(self):
        token = self.page_token(self.owner)
        response = self.client.post(self.url, HTTP_X_CSRFTOKEN=token,
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        self.assertFalse(LibraryFile.objects.filter(pk=self.file.pk).exists())
        self.assertFalse(self.storage.exists(self.name))

    def test_missing_token_does_not_delete(self):
        self.page_token(self.owner)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertTrue(self.storage.exists(self.name))
        self.assertTrue(LibraryFile.objects.filter(pk=self.file.pk).exists())

    def test_other_user_cannot_delete_even_with_valid_token(self):
        token = self.page_token(self.other)
        self.assertEqual(self.client.post(self.url, HTTP_X_CSRFTOKEN=token).status_code, 403)
        self.assertTrue(self.storage.exists(self.name))
        self.assertTrue(LibraryFile.objects.filter(pk=self.file.pk).exists())

    def test_get_does_not_delete(self):
        self.page_token(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertTrue(self.storage.exists(self.name))

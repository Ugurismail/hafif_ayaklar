from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import OperationalError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from .middleware import ServerTimingMiddleware
from .models import (
    Answer, Notification, PDFExportJob, Question, QuestionFollow,
    SavedCollection, SavedCollectionItem, SavedItem,
)
from .views.error_views import custom_500_view, custom_502_view


class PersonalDataTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='owner')
        self.other = User.objects.create_user(username='other')
        self.client.force_login(self.owner)
        self.question = Question.objects.create(user=self.other, question_text='Deneme başlığı')
        self.answer = Answer.objects.create(user=self.owner, question=self.question, answer_text='Seçilen yazı')
        self.foreign = Answer.objects.create(user=self.other, question=self.question, answer_text='Diğer yazı')
        self.saved = SavedItem.objects.create(
            user=self.owner, content_type=ContentType.objects.get_for_model(Answer), object_id=self.answer.pk,
        )
        self.collection = SavedCollection.objects.create(user=self.owner, name='A <b> & B')
        self.url = reverse('saved_collections_home')

    def test_only_consistent_collection_memberships_are_displayed_and_counted(self):
        other_saved = SavedItem.objects.create(
            user=self.other, content_type=self.saved.content_type, object_id=self.answer.pk,
        )
        other_collection = SavedCollection.objects.create(user=self.other, name='Başkasının koleksiyonu')
        # Normal save() rejects a mismatched pair. Simulate an inconsistent old import.
        SavedCollectionItem.objects.bulk_create([
            SavedCollectionItem(saved_item=self.saved, collection=self.collection),
            SavedCollectionItem(saved_item=self.saved, collection=other_collection),
            SavedCollectionItem(saved_item=other_saved, collection=self.collection),
        ])
        page = self.client.get(self.url, {'collection': self.collection.pk})
        self.assertEqual(page.status_code, 200)
        self.assertIn('no-store', page['Cache-Control'])
        self.assertEqual(page.context['collections'][0]['item_count'], 1)
        self.assertEqual(page.context['saved_items'][0]['collections'], [self.collection])
        self.assertContains(page, 'A &lt;b&gt; &amp; B')
        self.assertNotContains(page, other_collection.name)
        self.assertEqual(self.client.get(self.url, {'collection': other_collection.pk}).context['saved_items'], [])

    def test_unusable_collection_filter_redirects_without_changing_links(self):
        for invalid in ('²', '9' * 40, '-1'):
            self.assertRedirects(self.client.get(self.url, {'collection': invalid}), self.url,
                                 fetch_redirect_response=False)

    def test_repeating_collection_choice_does_not_duplicate_membership(self):
        url = reverse('update_saved_item_collections', args=[self.saved.pk])
        for _ in range(2):
            result = self.client.post(url, {'collection_ids': [self.collection.pk, self.collection.pk]})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(len(result.json()['collections']), 1)
        self.assertEqual(self.saved.collection_links.count(), 1)

    def test_follow_notification_and_subscription_commit_together(self):
        url = reverse('follow_question', args=[self.question.pk])
        with patch.object(Notification, 'create_question_follow_notification', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.post(url)
        self.assertFalse(QuestionFollow.objects.filter(user=self.owner, question=self.question).exists())
        for _ in range(2):
            self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(Notification.objects.filter(
            recipient=self.other, related_question=self.question, notification_type='question_follow',
        ).count(), 1)

    def test_export_filters_never_include_another_authors_entry(self):
        data = {'entry_ids': f'{self.answer.pk},{self.foreign.pk}', 'order': 'custom'}
        for fmt in ('json', 'docx'):
            with self.subTest(fmt=fmt):
                name = 'download_entries_' + fmt
                denied = self.client.post(reverse(name, args=[self.other.username]), data)
                self.assertEqual(denied.status_code, 403)
                result = self.client.post(reverse(name, args=[self.owner.username]), data)
                self.assertEqual(result.status_code, 200)
                self.assertIn('no-store', result['Cache-Control'])
                if fmt == 'json':
                    self.assertEqual([e['answer_id'] for e in result.json()['entries']], [self.answer.pk])
                    self.assertNotContains(result, self.foreign.answer_text)
                else:
                    with ZipFile(BytesIO(result.content)) as doc:
                        content = doc.read('word/document.xml').decode()
                    self.assertIn(self.answer.answer_text, content)
                    self.assertNotIn(self.foreign.answer_text, content)

    def test_invalid_export_filters_never_fall_back_to_everything(self):
        for fmt in ('json', 'docx', 'paper', 'xlsx', 'pdf'):
            url = reverse('download_entries_' + fmt, args=[self.owner.username])
            for selection in ({'entry_ids': '1,bozuk'}, {'entry_ids': ','}, {'root_question_id': 'bozuk'},
                              {'root_question_id': '9' * 40}):
                with self.subTest(fmt=fmt, selection=selection):
                    response = self.client.post(url, {**selection, 'background': '1'})
                    self.assertEqual(response.status_code, 400)
                    self.assertIn('error', response.json())
                    self.assertNotIn('Content-Disposition', response)
        self.assertFalse(PDFExportJob.objects.exists())

    def test_member_cannot_enter_admin_and_staff_can_view_index(self):
        url = reverse('admin:index')
        self.assertRedirects(self.client.get(url), reverse('admin:login') + '?next=' + url,
                             fetch_redirect_response=False)
        self.owner.is_staff = True
        self.owner.save(update_fields=['is_staff'])
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_password_change_keeps_current_session_and_invalidates_old_password(self):
        self.owner.set_password('old-demo-123')
        self.owner.save(update_fields=['password'])
        self.client.force_login(self.owner)
        response = self.client.post(reverse('password_change'), {
            'old_password': 'old-demo-123', 'new_password1': 'new-sample-9123',
            'new_password2': 'new-sample-9123',
        })
        self.assertRedirects(response, reverse('password_change_done'))
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.check_password('old-demo-123'))
        self.assertTrue(self.owner.check_password('new-sample-9123'))


class PublicPagesTests(TestCase):
    def test_german_course_lesson_and_level_tests_open(self):
        from .german_course_data import GERMAN_LESSONS

        home = self.client.get(reverse('german_course_home'))
        self.assertGreater(home.context['course_totals']['live_lessons'], 0)
        for level in ('a1', 'a2'):
            with self.subTest(level=level):
                slug = GERMAN_LESSONS[level][0]['slug']
                result = self.client.get(reverse('german_lesson_detail', args=[level, slug]))
                self.assertEqual(result.context['lesson']['slug'], slug)
                test_page = self.client.get(reverse('german_level_test', args=[level]))
                self.assertTrue(test_page.context['assessment'])

    def test_missing_topic_keeps_404_status_and_site_template(self):
        page = self.client.get(reverse('question_detail', args=['olmayan-baslik']))
        self.assertEqual(page.status_code, 404)
        self.assertTemplateUsed(page, '404.html')


class FailureAndTimingTests(SimpleTestCase):
    def test_server_errors_survive_unavailable_template_dependencies(self):
        request = RequestFactory().get('/private/')
        with patch('core.views.error_views.render', side_effect=OperationalError('private-detail')):
            for handler, code in ((custom_500_view, 500), (custom_502_view, 502)):
                response = handler(request)
                self.assertContains(response, 'Ana Sayfaya Dön', status_code=code)
                self.assertNotIn(b'private', response.content)
                self.assertIn('no-store', response['Cache-Control'])

    def test_slow_logs_are_aggregate_and_allowlisted(self):
        middleware = ServerTimingMiddleware(lambda _: HttpResponse())
        request = RequestFactory().get('/messages/private-user/?q=private-query', HTTP_X_TEST='private-header')
        for view in ('message_detail', 'online_chat_messages', 'search', 'money_tracker_data'):
            request.resolver_match = SimpleNamespace(view_name=view)
            with patch('core.middleware.time.perf_counter', side_effect=[1, 2]), \
                    self.assertLogs('core.middleware', 'INFO') as capture:
                response = middleware(request)
            self.assertIn(f'Slow view {view} GET total=1000ms', capture.output[0])
            self.assertNotIn('private', str(capture.output))
            self.assertNotIn('private', response['Server-Timing'])
        for view, elapsed in (('unknown', 2), ('message_detail', 0.5)):
            request.resolver_match = SimpleNamespace(view_name=view)
            with patch('core.middleware.time.perf_counter', side_effect=[0, elapsed]), \
                    self.assertNoLogs('core.middleware', 'INFO'):
                middleware(request)

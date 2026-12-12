from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Answer, Kenarda, Question


class DraftSafetyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.writer = User.objects.create_user(username='author')
        cls.other = User.objects.create_user(username='other')
        cls.topic = Question.objects.create(question_text='Konu', user=cls.writer)
        cls.answer = Answer.objects.create(user=cls.writer, question=cls.topic, answer_text='Eski')
        cls.edit = Kenarda.objects.create(user=cls.writer, question=cls.topic, answer=cls.answer,
                                          draft_source='answer_edit', content='Düzenlemem')
        cls.new = Kenarda.objects.create(user=cls.writer, question=cls.topic, content='Yeni taslak')
        cls.urls = [
            reverse('question_detail', args=[cls.topic.slug]),
            reverse('add_answer', args=[cls.topic.slug]),
            reverse('single_answer', args=[cls.topic.slug, cls.answer.pk]),
        ]

    def setUp(self):
        self.client.force_login(self.writer)

    def test_independent_publication_keeps_all_drafts(self):
        for url in self.urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, {'answer_text': 'Ayrı entry'}).status_code, 302)
                self.assertCountEqual(Kenarda.objects.values_list('pk', flat=True), [self.edit.pk, self.new.pk])

    def test_only_selected_draft_consumed(self):
        for url in self.urls:
            with self.subTest(url=url):
                selected = Kenarda.objects.create(user=self.writer, question=self.topic, content='İkinci')
                response = self.client.post(url, {'draft_id': selected.pk, 'answer_text': 'Son metin'})
                self.assertEqual(response.status_code, 302)
                self.assertCountEqual(Kenarda.objects.values_list('pk', flat=True), [self.edit.pk, self.new.pk])

    def test_wrong_context_and_invalid_id_cannot_expose_or_consume_draft(self):
        foreign = Kenarda.objects.create(user=self.other, question=self.topic, content='Özel')
        other_topic = Question.objects.create(user=self.writer, question_text='Başka')
        elsewhere = Kenarda.objects.create(user=self.writer, question=other_topic, content='Başka taslak')
        for pk in (self.edit.pk, foreign.pk, elsewhere.pk, 'bad', '9'*25):
            url = self.urls[0] + f'?draft_id={pk}'
            self.assertFalse(self.client.get(url).context['draft_content'])
            self.client.post(url, {'answer_text': 'Bağımsız'})
            self.assertEqual(Kenarda.objects.count(), 4)

    def test_newer_version_survives_publish_from_stale_tab(self):
        url = self.urls[0] + f'?draft_id={self.new.pk}'
        page = self.client.get(url)
        self.assertContains(page, 'name="draft_version"')
        self.assertIn('no-store', page['Cache-Control'])
        self.new.content = 'Daha yeni'
        self.new.save()
        self.client.post(url, {'draft_version': page.context['draft_version'], 'answer_text': 'Eski sekme'})
        self.new.refresh_from_db()
        self.assertEqual(self.new.content, 'Daha yeni')

    def test_failed_reference_binding_rolls_back_publication(self):
        with patch('core.answer_drafts.bind_reference_history', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.post(self.urls[0], {'draft_id': self.new.pk, 'answer_text': 'Ayrı entry'})
        self.assertEqual(Answer.objects.count(), 1)
        self.assertEqual(Kenarda.objects.count(), 2)

    def test_private_list_and_direct_publish_ownership(self):
        self.assertIn('no-store', self.client.get(reverse('kenarda_list'))['Cache-Control'])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('kenarda_gonder', args=[self.edit.pk])).status_code, 404)
        self.assertTrue(Kenarda.objects.filter(pk=self.edit.pk).exists())

    def test_save_then_publish_in_same_editor_preserves_other_work(self):
        data = {'question_id': self.topic.pk, 'draft_id': '', 'content': 'Yeni bir metin'}
        response = self.client.post(reverse('kenarda_save'), data, content_type='application/json')
        saved = response.json()
        self.assertNotEqual(saved['draft_id'], self.new.pk)
        data.update(draft_id=saved['draft_id'], draft_version=saved['draft_version'], content='Son metin')
        latest = self.client.post(reverse('kenarda_save'), data, content_type='application/json').json()
        self.assertEqual(latest['draft_id'], saved['draft_id'])
        stale = self.client.post(reverse('kenarda_save'), data, content_type='application/json')
        self.assertEqual(stale.status_code, 409)
        self.client.post(self.urls[0], {**latest, 'answer_text': 'Yayın'})
        self.assertCountEqual(Kenarda.objects.values_list('pk', flat=True), [self.new.pk, self.edit.pk])

    def test_direct_send_rolls_back_and_preserves_draft_on_error(self):
        with patch('core.views.kenarda_views.bind_reference_history', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('kenarda_gonder', args=[self.new.pk]))
        self.assertEqual(Answer.objects.count(), 1)
        self.assertEqual(Kenarda.objects.count(), 2)

    def test_edit_accepts_only_draft_for_this_answer(self):
        response = self.client.post(reverse('edit_answer', args=[self.answer.pk]),
                                    {'draft_id': self.edit.pk, 'answer_text': 'Düzenlendi'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Kenarda.objects.get(), self.new)

    def test_anonymous_and_other_users_cannot_read_draft(self):
        for user in (self.other, None):
            if user:
                self.client.force_login(user)
            else:
                self.client.logout()
            for url in (self.urls[0], self.urls[2]):
                response = self.client.get(url, {'draft_id': self.new.pk})
                self.assertNotContains(response, self.new.content)

    def test_list_cannot_delete_or_send_a_newer_version(self):
        version = self.new.updated_at.isoformat()
        self.assertContains(self.client.get(reverse('kenarda_list')), f'data-version="{version}"')
        self.new.content = 'Özel, son sürüm'
        self.new.save()
        for route in ('kenarda_sil', 'kenarda_gonder'):
            response = self.client.post(reverse(route, args=[self.new.pk]), {'draft_version': version})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(Answer.objects.count(), 1)
            self.new.refresh_from_db()
            self.assertEqual(self.new.content, 'Özel, son sürüm')

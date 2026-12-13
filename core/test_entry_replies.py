from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import Answer, Question


class EntryRepliesTests(TestCase):
    headers = {'X-Entry-Section': 'replies', 'X-Requested-With': 'XMLHttpRequest'}

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(username='entry-reader')
        cls.topic = Question.objects.create(user=cls.author, question_text='Tek entry ve başlık')
        cls.entry = Answer.objects.create(user=cls.author, question=cls.topic, answer_text='Odak metni')
        cls.url = reverse('single_answer', args=[cls.topic.slug, cls.entry.pk])

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def reply(self, text='Diğer entry'):
        return Answer.objects.create(user=self.author, question=self.topic, answer_text=text)

    def test_topic_retains_all_pages_and_entry_order(self):
        entries = [self.entry] + [self.reply(f'Metin {i}') for i in range(21)]
        url = reverse('question_detail', args=[self.topic.slug])
        ids = []
        for page, count in enumerate([10, 10, 2], start=1):
            response = self.client.get(url, {'a_page': page})
            answers = response.context['answers_page']
            self.assertEqual(len(answers), count)
            for answer in answers:
                self.assertContains(response, answer.answer_text)
                ids.append(answer.pk)
        self.assertEqual(ids, [entry.pk for entry in entries])

    def test_direct_link_defers_other_cards_and_does_not_repeat_focus(self):
        other = self.reply()
        response = self.client.get(reverse('entry_permalink', args=[self.entry.pk]), follow=True)
        self.assertContains(response, 'Odak metni')
        self.assertContains(response, 'id="show-all-answers"')
        self.assertNotContains(response, other.answer_text)
        self.assertContains(response, 'jquery-3.6.0.min.js', count=1)
        fragment = self.client.get(self.url, headers=self.headers)
        self.assertEqual(fragment['X-Entry-Section'], 'replies')
        self.assertContains(fragment, other.answer_text, count=1)
        self.assertNotContains(fragment, self.entry.answer_text)
        self.assertNotContains(fragment, '<html')
        for result in (response, fragment):
            self.assertIn('X-Entry-Section', result['Vary'])
            self.assertIn('no-store', result['Cache-Control'])

    def test_fragment_controls_belong_only_to_owner(self):
        other = self.reply()
        edit = reverse('edit_answer', args=[other.pk])
        self.client.force_login(self.author)
        response = self.client.get(self.url, headers=self.headers)
        self.assertContains(response, edit)
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.client.logout()
        self.assertNotContains(self.client.get(self.url, headers=self.headers), edit)

    def test_stale_or_wrong_topic(self):
        self.assertNotContains(self.client.get(self.url), 'id="show-all-answers"')
        self.assertContains(self.client.get(self.url, headers=self.headers), 'Başka yanıt kalmadı')
        topic = Question.objects.create(user=self.author, question_text='Başka başlık')
        path = reverse('single_answer', args=[topic.slug, self.entry.pk])
        self.assertEqual(self.client.get(path, headers=self.headers).status_code, 404)
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_batch_cursor_preserves_order_even_when_previous_row_is_deleted(self):
        Answer.objects.bulk_create([
            Answer(question=self.topic, user=self.author, answer_text=f'Cevap {n}') for n in range(321)
        ])
        replies = list(self.topic.answers.exclude(pk=self.entry.pk).order_by('pk'))
        Answer.objects.filter(question=self.topic).update(created_at=self.entry.created_at)
        cursor = 'start'
        for start, stop in [(0, 20), (20, 320), (320, 321)]:
            response = self.client.get(self.url, headers={**self.headers, 'X-Entry-Cursor': cursor})
            self.assertEqual(response.context['answers'], replies[start:stop])
            self.assertIn('X-Entry-Cursor', response['Vary'])
            self.assertIn('no-store', response['Cache-Control'])
            cursor = response.get('X-Entry-Next')
            if start == 0:
                replies[19].delete()
        self.assertIsNone(cursor)
        # Cached v1.4/v1.5 scripts still receive all the remaining replies at once.
        self.assertEqual(len(self.client.get(self.url, headers=self.headers).context['answers']), 320)

    def test_cursor_must_belong_to_the_focused_entry(self):
        other = self.reply()
        for _ in range(20):
            self.reply()
        headers = {**self.headers, 'X-Entry-Cursor': 'start'}
        cursor = self.client.get(self.url, headers=headers)['X-Entry-Next']
        path = reverse('single_answer', args=[self.topic.slug, other.pk])
        headers['X-Entry-Cursor'] = cursor
        self.assertEqual(self.client.get(path, headers=headers).status_code, 404)
        headers['X-Entry-Cursor'] = cursor + 'x'
        self.assertEqual(self.client.get(self.url, headers=headers).status_code, 404)

    def test_readers_skip_editor_assets_and_members_keep_the_toolbar(self):
        self.reply()
        home = reverse('user_homepage')
        topic = reverse('question_detail', args=[self.topic.slug])
        for path in [home, topic, self.url]:
            response = self.client.get(path)
            self.assertNotContains(response, 'js/answer_form.js')
            self.assertNotContains(response, 'id="kaynakRefModal"')
            self.assertNotContains(response, 'id="diagramEditorModal"')
            self.assertContains(response, 'html/diagram_modals.html')
            self.assertContains(response, 'id="shareModal"')
        self.client.force_login(self.author)
        self.assertNotContains(self.client.get(home), 'js/answer_form.js')
        for path in [topic, self.url]:
            response = self.client.get(path)
            self.assertContains(response, 'js/answer_form.js', count=1)
            self.assertContains(response, 'id="kaynakRefModal"', count=1)
            self.assertContains(response, 'name="answer_text"')

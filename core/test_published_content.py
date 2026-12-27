from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Answer, AnswerFollow, Poll, Question, QuestionFollow, Vote
from .templatetags import custom_tags as tags


class PublishedContentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user('page-author')
        cls.reader = User.objects.create_user('page-reader')
        cls.question = Question.objects.create(user=cls.author, question_text='Yeni soru')
        cls.answer = Answer.objects.create(user=cls.author, question=cls.question, answer_text='**Merhaba**')

    def setUp(self):
        for name in ('default', 'homepage_cards', 'published_text'):
            caches[name].clear()
            self.addCleanup(caches[name].clear)

    def test_cached_and_uncached_formatting_match(self):
        for text in ('Merhaba İstanbul!', 'İyi günler...', 'Örnek 12', '7. Liste', 'ilk\nikinci',
                     'Burası [örnek](https://example.com)', 'deneme.org', '$a^2$ #etiket',
                     '<script>alert(1)</script>', r'\#123', 'a & b', 'bir **deneme**'):
            with self.subTest(text=text):
                expected = tags.safe_markdownify(text)
                self.assertEqual(tags.published_markdown(text), expected)
                self.assertEqual(tags.published_markdown(text), expected)

    def test_plain_paragraphs_keep_markdown_line_breaks_and_links(self):
        for text in ('Merhaba. Bugün nasıl?\nBir de bu var.\n\nYeni paragraf...',
                     'Örnek: Bir (iki) üç. “Sabah” dedim.', 'Yazı.\n\n\nYeni satır',
                     'Bak: site.org', 'Örnek.\n1. Liste', 'Bir\n---', 'Bir  \nİki',
                     'İkinci satır\n    kod', 'Bir\n== Başlık', 'Metin <i>italik</i>',
                     'Metin...site.net', 'Metin\n', 'Bir **kod** ve #etiket', 'Bir & iki'):
            with self.subTest(text=text):
                self.assertEqual(tags.published_markdown(text), tags.safe_markdownify(text))
        with patch.object(tags, '_prepare_markdown') as slow:
            tags.published_markdown('Bir gün. Bir daha.\n\nGeri döndü.')
            slow.assert_not_called()

    def test_cache_reuses_body_but_never_freezes_references(self):
        source = f'**Bakınız** #{self.answer.pk}'
        href = reverse('entry_permalink', args=[self.answer.pk])
        self.assertIn(href, tags.published_markdown(source))
        self.answer.delete()
        with patch.object(tags, '_prepare_markdown', wraps=tags._prepare_markdown) as prepare:
            self.assertNotIn(href, tags.published_markdown(source))
            prepare.assert_not_called()
            self.assertIn('yeni', tags.published_markdown(source + ' yeni'))
            prepare.assert_called_once()

    def test_follows_polls_votes_and_timing_are_request_local(self):
        poll = Poll.objects.create(question_text='Anket', related_question=self.question,
                                   created_by=self.author, end_date=timezone.now()+timedelta(days=1))
        QuestionFollow.objects.create(user=self.reader, question=self.question)
        AnswerFollow.objects.create(user=self.reader, answer=self.answer)
        Vote.objects.create(user=self.reader, content_object=self.answer, value=-1)
        for user, follows in [(self.reader, True), (self.author, False)]:
            self.client.force_login(user)
            for name, args in [('question_detail', [self.question.slug]),
                               ('single_answer', [self.question.slug, self.answer.pk])]:
                response = self.client.get(reverse(name, args=args))
                self.assertContains(response, f'data-poll-id="{poll.pk}"')
                self.assertEqual(response.context['user_is_following_question'], follows)
                if name == 'single_answer':
                    self.assertEqual(response.context['user_is_following_focused_answer'], follows)
                    answer = response.context['focused_answer']
                else:
                    self.assertEqual(self.answer.pk in response.context['followed_answer_ids'], follows)
                    answer = response.context['answers_page'][0]
                self.assertEqual(answer.user_vote_value, -1 if follows else 0)
                for metric in ('page-data', 'page-render', 'page-cpu'):
                    self.assertIn(metric + ';dur=', response['Server-Timing'])

    def test_logo_navigation_is_progressive_for_members_only(self):
        Answer.objects.bulk_create([
            Answer(question=self.question, user=self.author, answer_text=f'Yazı {i}')
            for i in range(24)
        ])
        self.assertEqual(len(self.client.get('/?quick_home=1').context['random_items']), 20)
        self.client.force_login(self.reader)
        first = self.client.get('/?quick_home=1')
        self.assertEqual(len(first.context['random_items']), 4)
        token = first.context['remaining_home_cards']
        rest = self.client.get('/', HTTP_X_HOME_CARDS=token)
        self.assertEqual(len(rest.context['random_items']), 16)
        combined = first.context['random_items'] + rest.context['random_items']
        self.assertEqual(len({answer.pk for answer in combined}), 20)
        self.assertEqual(len(self.client.get('/').context['random_items']), 20)

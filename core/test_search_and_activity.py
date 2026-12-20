from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .models import Answer, Hashtag, HashtagUsage, OnlineChatMessage, Question, UserProfile
from .views.online_chat_views import _advance_read_time, cleanup_old_online_chat_messages


class SearchPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username='marti')
        cls.other = User.objects.create_user(username='vapur')
        cls.topic = Question.objects.create(user=cls.owner, question_text='Gece vapuru')
        cls.entries = [Answer.objects.create(
            user=cls.other, question=cls.topic, answer_text=f'İstanbul ışıkları {n}'
        ) for n in range(31)]
        cls.second = Question.objects.create(user=cls.other, question_text='İstanbul ışıkları ve kıyı')
        cls.page = reverse('search')
        cls.more = reverse('load_more_search_results')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_order_and_pagination_match_on_both_routes(self):
        expected = [('question', self.topic.pk), *(('answer', a.pk) for a in self.entries),
                    ('question', self.second.pk)]
        seen = []
        for n in range(3):
            html = self.client.get(self.page, {'page': n + 1})
            data = self.client.get(self.more, {'offset': n * 15}).json()
            items = [(row['type'], row['object'].pk) for row in html.context['results']]
            self.assertEqual(items, [(row['type'], row['id']) for row in data['results']])
            self.assertEqual(data['total'], len(expected))
            self.assertEqual(data['has_more'], n < 2)
            seen.extend(items)
        self.assertEqual(seen, expected)
        self.assertContains(html, reverse('single_answer', args=[self.topic.slug, self.entries[-1].pk]))
        self.assertContains(html, 'id="advancedSearchModal"', count=1)

    def test_ties_are_stable_even_when_model_ids_overlap(self):
        instant = timezone.now()
        Question.objects.update(created_at=instant)
        Answer.objects.update(created_at=instant)
        response = self.client.get(self.more, {'limit': 4}).json()
        self.assertEqual([(row['type'], row['id']) for row in response['results']],
                         [('question', self.topic.pk), ('question', self.second.pk),
                          ('answer', self.entries[0].pk), ('answer', self.entries[1].pk)])

    def test_filters_are_shared_and_turkish_content_is_kept(self):
        self.client.force_login(self.owner)
        self.owner.userprofile.following.add(self.other.userprofile)
        tag = Hashtag.objects.create(name='kıyı')
        HashtagUsage.objects.create(hashtag=tag, question=self.second)
        HashtagUsage.objects.create(hashtag=tag, answer=self.entries[18])
        params = dict(q='İstanbul', keywords='ışıkları', username='vapur',
                      followed_only='1', hashtag='kıyı')
        for scope, expected in [('all', [self.entries[18], self.second]), ('answer', [self.entries[18]]),
                                ('question', [self.second])]:
            params['search_in'] = scope
            page = self.client.get(self.page, params)
            self.assertEqual([row['object'] for row in page.context['results']], expected)
            self.assertEqual(self.client.get(self.more, params).json()['total'], len(expected))
        self.owner.userprofile.following.clear()
        self.assertFalse(self.client.get(self.more, params).json()['results'])
        self.assertEqual(self.client.get(self.more, {'hashtag': 'absent'}).json()['total'], 0)

    def test_dates_include_whole_local_day_and_no_adjacent_days(self):
        midnight = timezone.make_aware(datetime(2025, 4, 3))
        for n, delta in enumerate((-1, 0, 86399, 86400)):
            Answer.objects.filter(pk=self.entries[n].pk).update(created_at=midnight + timedelta(seconds=delta))
        params = dict(date_from='2025-04-03', date_to='2025-04-03', search_in='answer')
        rows = self.client.get(self.more, params).json()['results']
        self.assertEqual([r['id'] for r in rows], [self.entries[1].pk, self.entries[2].pk])
        self.assertFalse(self.client.get(self.more, {'date_from': 'invalid'}).json()['results'])

    def test_more_questions_count_only_related_entries_including_empty_topics(self):
        empty = Question.objects.create(user=self.owner, question_text="Henüz boş")
        Question.objects.update(created_at=timezone.now())
        url = reverse('load_more_questions')
        first = self.client.get(url, {'limit': 1}).json()
        self.assertEqual(first['questions'], [{'slug': empty.slug, 'text': empty.question_text, 'answers_count': 0}])
        self.assertEqual(first['total'], 3)
        rest = self.client.get(url, {'offset': first['next_offset']}).json()
        self.assertFalse(rest['has_more'])
        self.assertEqual([q['slug'] for q in rest['questions']], [self.second.slug, self.topic.slug])
        for row in rest['questions']:
            self.assertEqual(row['answers_count'], Answer.objects.filter(question__slug=row['slug']).count())

    def test_only_visible_cards_are_loaded_with_their_relations(self):
        with CaptureQueriesContext(connection) as queries:
            data = self.client.get(self.more, {'offset': 3}).json()
        self.assertEqual(len(data['results']), 15)
        selects = [q['sql'] for q in queries if 'SELECT ' in q['sql']]
        self.assertTrue(any('UNION ALL' in sql and 'LIMIT 15' in sql for sql in selects), selects)
        self.assertLessEqual(len(selects), 5)
        self.assertEqual(sum('answer_text' in sql for sql in selects), 1)

    def test_suggestions_keep_legacy_totals_and_skip_counts_in_navbar(self):
        url = reverse('search_suggestions')
        legacy = self.client.get(url, {'q': 'vapur'}).json()
        self.assertEqual(legacy['total'], 1)
        self.assertEqual([v['type'] for v in legacy['suggestions']], ['user', 'question'])
        with CaptureQueriesContext(connection) as queries:
            first = self.client.get(url, {'compact': 1, 'q': 'ı', 'limit': 1}).json()
        self.assertFalse(any('COUNT(' in q['sql'] for q in queries))
        self.assertEqual(len(first['suggestions']), 1)
        first = self.client.get(url, {'compact': 1, 'limit': 1}).json()
        self.assertEqual(first['next_offset'], 1)
        last = self.client.get(url, {'compact': 1, 'limit': 1, 'offset': 1}).json()
        self.assertFalse(last['has_more'])
        self.assertEqual(last['suggestions'][0]['label'], self.topic.question_text)


class ChatPollingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.viewer = User.objects.create_user(username='reader')
        self.author = User.objects.create_user(username='writer')
        self.client.force_login(self.viewer)
        self.url = reverse('online_chat_messages')
        self.profile = self.viewer.userprofile
        self.profile.online_chat_last_read_at = timezone.now() - timedelta(days=1)
        self.profile.save(update_fields=['online_chat_last_read_at'])

    def test_only_new_messages_advance_read_marker_and_clear_cached_badge(self):
        msg = OnlineChatMessage.objects.create(user=self.author, body='selam')
        badge = self.client.get('/navbar/status/')
        self.assertEqual(badge['X-Status-User'], str(self.viewer.pk))
        self.assertEqual(badge.json()['online_chat_count'], 1)
        response = self.client.get(self.url, {'mark_read': '1'})
        self.assertEqual(response.json()['messages'][0]['id'], msg.id)
        self.assertIn('no-store', response['Cache-Control'])
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.online_chat_last_read_at, msg.created_at)
        self.assertEqual(self.client.get('/navbar/status/').json()['online_chat_count'], 0)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url, {'after': msg.pk, 'mark_read': '1'})
        self.assertFalse(response.json()['messages'])
        self.assertFalse(any('UPDATE' in q['sql'] and 'online_chat_last_read_at' in q['sql'] for q in queries))
        new = OnlineChatMessage.objects.create(user=self.author, body='yeni')
        response = self.client.get(self.url, {'after': msg.pk, 'mark_read': '1'})
        self.assertEqual([m['id'] for m in response.json()['messages']], [new.pk])

    def test_read_marker_never_moves_backwards_and_passive_fetch_preserves_unread(self):
        msg = OnlineChatMessage.objects.create(user=self.author, body='selam')
        self.assertEqual(self.client.get(self.url).json()['unread_count'], 1)
        newer = msg.created_at + timedelta(seconds=1)
        UserProfile.objects.filter(pk=self.profile.pk).update(online_chat_last_read_at=newer)
        _advance_read_time(self.profile, msg.created_at)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.online_chat_last_read_at, newer)

    def test_cleanup_retries_after_failure_and_runs_once_per_cache_interval(self):
        now = timezone.now()
        old = OnlineChatMessage.objects.create(user=self.viewer, body="expired")
        OnlineChatMessage.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=8))
        with patch.object(OnlineChatMessage.objects, 'filter', side_effect=RuntimeError('db busy')):
            with self.assertRaises(RuntimeError):
                cleanup_old_online_chat_messages(now)
        cleanup_old_online_chat_messages(now)
        self.assertFalse(OnlineChatMessage.objects.filter(pk=old.pk).exists())
        with self.assertNumQueries(0):
            cleanup_old_online_chat_messages(now)

    def test_chat_panel_has_no_hardcoded_pending_state(self):
        response = self.client.get(reverse('user_homepage'))
        self.assertContains(response, 'id="onlineChatMessages"')
        self.assertNotContains(response, 'Mesajlar yükleniyor')
        self.assertNotContains(response, 'Çevrimiçi kullanıcılar yükleniyor')
        self.assertEqual(self.client.get(self.url, {'mark_read': '1'}).json()['messages'], [])

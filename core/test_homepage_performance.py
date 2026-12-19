import re
import time
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache, caches
from django.test import TestCase

from .answer_git import attach_answer_revision_metadata
from .content_link_preload import preload_content_links
from .models import (
    Answer,
    AnswerRevision,
    AnswerRevisionApproval,
    AnswerSuggestion,
    Definition,
    Question,
    Reference,
    SavedItem,
    Vote,
)
from .services import VoteSaveService
from .views.site_views import _attach_homepage_answer_content
from .templatetags.custom_tags import mention_link, ref_link, reference_link, tanim_link


class ContentLinkPreloadTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="hedefkullanici", password="pass")
        self.question = Question.objects.create(question_text="Hedef baslik", user=self.user)
        self.definition = Definition.objects.create(
            user=self.user,
            question=self.question,
            definition_text="Toplu yuklenen tanim.",
        )
        self.reference = Reference.objects.create(
            author_surname="Yazar",
            author_name="Ad",
            year=2026,
            metin_ismi="Metin",
            rest="Yayinevi",
            created_by=self.user,
        )

    def test_embedded_links_use_bulk_loaded_objects_without_extra_queries(self):
        snippets = [
            f"(tanim:Kavram:{self.definition.id})",
            f"(kaynak:{self.reference.id}, sayfa:12)",
            "(ref:Hedef baslik)",
            "@hedefkullanici",
        ]

        with preload_content_links(snippets):
            with self.assertNumQueries(0):
                definition_html = str(tanim_link(snippets[0]))
                reference_html = str(reference_link(snippets[1]))
                question_html = str(ref_link(snippets[2]))
                mention_html = str(mention_link(snippets[3]))

        self.assertIn("Toplu yuklenen tanim.", definition_html)
        self.assertIn("Yazar, Ad", reference_html)
        self.assertIn(self.question.slug, question_html)
        self.assertIn("hedefkullanici", mention_html)


class RevisionMetadataQueryTests(TestCase):
    def test_revision_counts_suggestions_and_approvals_are_loaded_in_two_queries(self):
        owner = User.objects.create_user(username="owner", password="pass")
        question = Question.objects.create(question_text="Surum testi", user=owner)
        answer = Answer.objects.create(question=question, user=owner, answer_text="Ilk metin")
        first_revision = answer.revisions.get(revision_no=1)
        first_revision.is_current = False
        first_revision.save(update_fields=["is_current"])
        current_revision = AnswerRevision.objects.create(
            answer=answer,
            parent_revision=first_revision,
            base_revision=first_revision,
            created_by=owner,
            content="Guncel metin",
            revision_no=2,
            source="author_edit",
            is_current=True,
        )
        AnswerSuggestion.objects.create(
            answer=answer,
            base_revision=current_revision,
            proposed_by=owner,
            proposed_text="Onerilen metin",
            status="open",
        )
        AnswerRevisionApproval.objects.create(
            revision=current_revision,
            user=owner,
            status="approved",
        )

        with self.assertNumQueries(2):
            attach_answer_revision_metadata([answer], current_user=owner)

        self.assertEqual(answer.revision_count, 2)
        self.assertEqual(answer.open_suggestion_count, 1)
        self.assertEqual(answer.contributor_usernames, ["owner"])
        self.assertTrue(answer.current_user_revision_approval)


class SaveInfoQueryTests(TestCase):
    def test_save_count_and_current_user_state_are_loaded_in_one_query(self):
        owner = User.objects.create_user(username="save-owner", password="pass")
        other = User.objects.create_user(username="save-other", password="pass")
        question = Question.objects.create(question_text="Kaydetme testi", user=owner)
        answer = Answer.objects.create(question=question, user=owner, answer_text="Metin")
        content_type = ContentType.objects.get_for_model(Answer)
        SavedItem.objects.create(
            user=owner,
            content_type=content_type,
            object_id=answer.id,
        )
        SavedItem.objects.create(
            user=other,
            content_type=content_type,
            object_id=answer.id,
        )

        with self.assertNumQueries(1):
            saved_ids, save_counts = VoteSaveService.get_save_info([answer], owner, Answer)

        self.assertEqual(saved_ids, {answer.id})
        self.assertEqual(save_counts, {answer.id: 2})


class HomepagePerformanceIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="homepage-owner", password="pass")
        self.question = Question.objects.create(question_text="Ana sayfa testi", user=self.user)
        self.answer = Answer.objects.create(
            question=self.question,
            user=self.user,
            answer_text="**Onemli** ana sayfa metni",
        )

    def tearDown(self):
        cache.clear()

    def test_homepage_exposes_timing_and_reuses_rendered_cards(self):
        first_response = self.client.get("/", HTTP_HOST="localhost")
        second_response = self.client.get("/", HTTP_HOST="localhost")

        self.assertEqual(first_response.status_code, 200)
        self.assertContains(second_response, "<strong>Onemli</strong>", html=True)
        timing = second_response.headers.get("Server-Timing", "")
        self.assertIn("db;dur=", timing)
        match = re.search(r'desc="(\d+) queries"', timing)
        self.assertIsNotNone(match)
        self.assertLessEqual(int(match.group(1)), 8)

    def test_login_landing_splits_one_sample_and_checks_signed_remainder(self):
        Answer.objects.bulk_create([
            Answer(question=self.question, user=self.user, answer_text=f"Ek {i}") for i in range(19)
        ])
        response = self.client.post("/login/", {
            "username": self.user.username, "password": "pass", "progressive_home": "1",
        })
        self.assertEqual(response.url, "/")
        first = self.client.get("/")
        token = first.context["remaining_home_cards"]
        self.assertContains(first, "answer random-item-card", count=4)
        self.assertContains(first, f'data-home-cards="{token}"')
        more = self.client.get("/", HTTP_X_HOME_CARDS=token, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(more["X-Home-Cards"], "1")
        self.assertIn("no-store", more["Cache-Control"])
        self.assertContains(more, "random-item-card", count=16)
        self.assertContains(more, "Profile Sabitle", count=16)
        ids = [a.pk for page in (first, more) for a in page.context["random_items"]]
        self.assertEqual(len(set(ids)), 20)
        self.assertFalse(self.client.get("/").context["remaining_home_cards"])
        self.assertEqual(self.client.get("/", HTTP_X_HOME_CARDS=token + "b").status_code, 400)
        self.client.force_login(User.objects.create_user(username="other-reader"))
        self.assertEqual(self.client.get("/", HTTP_X_HOME_CARDS=token).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get("/", HTTP_X_HOME_CARDS=token).status_code, 403)

    def test_deferred_cards_keep_order_user_actions_and_skip_deleted_entries(self):
        Answer.objects.bulk_create([
            Answer(question=self.question, user=self.user, answer_text=f"Test {i}") for i in range(7)
        ])
        ids = list(Answer.objects.order_by('pk').values_list('pk', flat=True))[::-1]
        self.client.force_login(self.user)
        session = self.client.session
        session["progressive_home"] = True
        session.save()
        with patch('core.views.site_views.random.sample', return_value=ids) as choose:
            first = self.client.get('/')
            choose.assert_called_once()
        self.assertEqual([a.pk for a in first.context['random_items']], ids[:4])
        token = first.context['remaining_home_cards']
        Answer.objects.filter(pk=ids[5]).delete()
        Vote.objects.create(user=self.user, content_object=self.answer, value=1)
        SavedItem.objects.create(user=self.user, content_object=self.answer)
        with patch('core.visits.record_visit') as visit:
            response = self.client.get('/', HTTP_X_HOME_CARDS=token, HTTP_USER_AGENT='Mozilla/5.0')
            visit.assert_not_called()
        self.assertEqual([a.pk for a in response.context['random_items']], [ids[4], *ids[6:]])
        self.assertIn(self.answer.pk, response.context['saved_answer_ids'])
        self.assertContains(response, 'voted-up', count=1)
        self.assertContains(response, 'bi-bookmark-fill', count=1)
        self.assertNotContains(response, '<html')
        with patch("django.core.signing.time.time", return_value=time.time() + 310):
            self.assertEqual(self.client.get('/', HTTP_X_HOME_CARDS=token).status_code, 400)

    def test_small_login_landing_does_not_request_extra_cards(self):
        self.client.post('/login/', {
            'username': self.user.username, 'password': 'pass', 'progressive_home': '1',
        })
        first = self.client.get('/')
        self.assertEqual(len(first.context['random_items']), 1)
        self.assertFalse(first.context['remaining_home_cards'])
        self.assertNotIn('progressive_home', self.client.session)

    def test_non_js_login_keeps_whole_homepage_and_other_redirects_stay_unchanged(self):
        Answer.objects.bulk_create([
            Answer(question=self.question, user=self.user, answer_text=f"Ek {i}") for i in range(8)
        ])
        credentials = dict(username=self.user.username, password="pass")
        self.client.post("/login/", credentials)
        self.assertEqual(len(self.client.get("/").context["random_items"]), 9)
        self.client.logout()
        response = self.client.post("/login/", dict(credentials, next="/statistics/", progressive_home="1"))
        self.assertEqual(response.url, "/statistics/")
        self.assertNotIn("progressive_home", self.client.session)


class HomepageCardCacheTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(username='card-author')
        cls.reader = User.objects.create_user(username='card-reader')
        cls.topic = Question.objects.create(user=cls.author, question_text='Kart denemesi')
        cls.answer = Answer.objects.create(user=cls.author, question=cls.topic, answer_text='**Özgürlük**')

    def setUp(self):
        for backend in (cache, caches['homepage_cards']):
            backend.clear()
            self.addCleanup(backend.clear)

    def test_recent_pool_fits_without_evicting_shared_keys(self):
        cache.set('unrelated', 'still here')
        answers = [
            Answer(pk=i + 1, updated_at=self.answer.updated_at, answer_text=f'Kart {i}')
            for i in range(500)
        ]
        with patch('core.views.site_views.render_answer_content_html', side_effect=str) as render:
            for offset in range(0, 500, 20):
                _attach_homepage_answer_content(answers[offset:offset + 20])
            self.assertEqual(_attach_homepage_answer_content(answers[::25]), 0)
            self.assertEqual(render.call_count, 500)
        self.assertEqual(cache.get('unrelated'), 'still here')

    def test_timestamp_preserving_edit_cannot_serve_previous_body(self):
        self.assertEqual(_attach_homepage_answer_content([self.answer]), 1)
        Answer.objects.filter(pk=self.answer.pk).update(answer_text='**Düzenlendi**')
        current = Answer.objects.get(pk=self.answer.pk)
        self.assertEqual(current.updated_at, self.answer.updated_at)
        self.assertEqual(_attach_homepage_answer_content([current]), 1)
        self.assertIn('<strong>Düzenlendi</strong>', current.card_rendered_html)
        self.assertNotIn('Özgürlük', current.card_rendered_html)

    def test_linked_cards_refresh_without_rebuilding_stable_cards(self):
        ref = Reference.objects.create(
            created_by=self.author, author_surname='İlk', author_name='Ad',
            metin_ismi='Kitap', year=2026, rest='Yayınevi',
        )
        linked = Answer.objects.create(user=self.author, question=self.topic, answer_text=f'(k:{ref.pk})')
        answers = [self.answer, linked]
        self.assertEqual(_attach_homepage_answer_content(answers), 2)
        self.assertIn('İlk', linked.card_rendered_html)
        Reference.objects.filter(pk=ref.pk).update(author_surname='Yeni')
        with patch('time.time', return_value=time.time() + 125):
            self.assertEqual(_attach_homepage_answer_content(answers), 1)
        self.assertIn('Yeni', linked.card_rendered_html)

    def test_large_rendered_card_is_displayed_but_not_retained(self):
        markup = '<p>' + 'ğ' * 10000 + '</p>'
        with patch('core.views.site_views.render_answer_content_html', return_value=markup):
            for _ in range(2):
                self.assertEqual(_attach_homepage_answer_content([self.answer]), 1)
                self.assertEqual(self.answer.card_rendered_html, markup)

    def test_warm_card_does_not_share_private_actions_votes_or_saves(self):
        Vote.objects.create(user=self.author, content_object=self.answer, value=1)
        SavedItem.objects.create(user=self.author, content_object=self.answer)
        self.client.force_login(self.author)
        owner = self.client.get('/')
        self.assertIn('1 rendered', owner['Server-Timing'])
        for name in ('home-data', 'home-cards', 'home-template', 'home-cpu', 'app', 'db', 'python'):
            self.assertRegex(owner['Server-Timing'], rf'{name};dur=[0-9.]+')
        self.assertNotIn(self.author.username, owner['Server-Timing'])
        self.assertEqual(owner.context['random_items'][0].user_vote_value, 1)
        self.assertIn(self.answer.pk, owner.context['saved_answer_ids'])
        self.assertContains(owner, 'class="ms-2 delete-answer-btn"')

        self.client.force_login(self.reader)
        reader = self.client.get('/')
        self.assertIn('0 rendered', reader['Server-Timing'])
        self.assertContains(reader, '<strong>Özgürlük</strong>')
        self.assertNotContains(reader, 'class="ms-2 delete-answer-btn"')
        self.assertEqual(reader.context['random_items'][0].user_vote_value, 0)
        self.assertNotIn(self.answer.pk, reader.context['saved_answer_ids'])
        self.assertNotIn('home-cards', self.client.get('/login/')['Server-Timing'])

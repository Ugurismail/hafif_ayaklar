from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Answer, Message, OnlineChatMessage, Question, UserProfile
from .views.message_views import _conversation_page
from .views.search_views import _result_cards, _search_keys


class MessagingPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reader = User.objects.create_user(username="inbox-reader")
        cls.peers = [User.objects.create_user(username=f"peer-{i}") for i in range(21)]
        now = timezone.now()
        for i, peer in enumerate(cls.peers):
            UserProfile.objects.get_or_create(user=peer)
            Message.objects.create(sender=peer, recipient=cls.reader, body=f"hello {i}",
                                   timestamp=now - timedelta(minutes=i))
        Message.objects.create(sender=cls.reader, recipient=cls.peers[0], body="same time", timestamp=now)
        Message.objects.create(sender=cls.peers[0], recipient=cls.peers[1], body="private")
        Message.objects.create(sender=cls.reader, recipient=cls.reader, body="self")

    def tearDown(self):
        cache.clear()

    def test_paged_threads_have_constant_query_count(self):
        for number, expected in [(1, 20), (2, 1)]:
            with self.subTest(page=number), self.assertNumQueries(4):
                page = _conversation_page(self.reader, number)
                self.assertEqual(page.paginator.count, 21)
                self.assertEqual(len(page), expected)
                for row in page:
                    self.assertEqual(row["unread_count"], 1)
                    self.assertEqual(row["user"].userprofile.user_id, row["user"].pk)
                    preview = row["latest_message"]
                    self.assertNotIn(preview.body, ("self", "private"))
                    self.assertTrue(preview.sender_id)
                    self.assertEqual(preview.timestamp, row["last_message_time"])
        first = _conversation_page(self.reader, 1)[0]
        self.assertEqual(first["latest_message"].body, "same time")
        self.assertEqual(first["user"], self.peers[0])

    def test_empty_inbox_and_outgoing_only_threads(self):
        author = User.objects.create_user(username="outgoing-only")
        self.assertFalse(_conversation_page(author, "invalid"))
        Message.objects.create(sender=author, recipient=self.reader, body="sent")
        page = _conversation_page(author, 999)
        self.assertEqual(page.number, 1)
        self.assertEqual(page[0]["unread_count"], 0)
        self.assertEqual(page[0]["latest_message"].body, "sent")
        self.assertEqual(page[0]["user"], self.reader)

    def test_inbox_and_detail_keep_direction_and_read_state(self):
        self.client.force_login(self.reader)
        inbox = self.client.get(reverse("message_list"))
        self.assertContains(inbox, "same time")
        self.assertNotContains(inbox, "hello 20")
        detail = self.client.get(reverse("message_detail", args=[self.peers[0].username]))
        self.assertContains(detail, "same time")
        self.assertContains(detail, "hello 0")
        self.assertFalse(Message.objects.filter(sender=self.peers[0], recipient=self.reader, is_read=False).exists())
        self.assertTrue(Message.objects.filter(sender=self.peers[1], recipient=self.reader, is_read=False).exists())

    def test_roster_opt_out_keeps_messages_and_read_tracking(self):
        self.client.force_login(self.reader)
        url = reverse("online_chat_messages")
        initial = self.client.get(url).json()
        self.assertEqual(initial["online_count"], len(initial["online_users"]))
        msg = OnlineChatMessage.objects.create(user=self.peers[0], body="new")
        delta = self.client.get(url, {"after": msg.pk - 1, "mark_read": 1, "roster": 0}).json()
        self.assertNotIn("online_users", delta)
        self.assertNotIn("online_count", delta)
        self.assertEqual([m["id"] for m in delta["messages"]], [msg.pk])
        self.assertEqual(delta["unread_count"], 0)
        self.assertGreaterEqual(UserProfile.objects.get(user=self.reader).online_chat_last_read_at, msg.created_at)

    def test_render_fields_loaded_with_search_cards(self):
        topic = Question.objects.create(user=self.reader, question_text="test heading")
        Answer.objects.create(question=topic, user=self.peers[0], answer_text="test entry")
        request = RequestFactory().get("/search/", {"q": "test"})
        request.user = self.reader
        with self.assertNumQueries(3):
            cards = _result_cards(_search_keys(request)[:15])
            self.assertEqual(len(cards), 2)
            for card in cards:
                obj = card["object"]
                self.assertTrue(obj.user.username)
                self.assertTrue(obj.created_at)
                if card["type"] == "answer":
                    self.assertEqual(obj.answer_text, "test entry")
                    obj = obj.question
                self.assertEqual(obj.question_text, topic.question_text)
                self.assertEqual(obj.slug, topic.slug)

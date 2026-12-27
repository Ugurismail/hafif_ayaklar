from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from lxml import html

from .models import Answer, Question, QuestionRelationship, StartingQuestion


class TopicToolsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reader = User.objects.create_user('topic-reader')
        cls.author = User.objects.create_user('topic-author')
        cls.reader.userprofile.following.add(cls.author.userprofile)
        cls.topic = Question.objects.create(user=cls.author, question_text='Göç yolu')
        cls.parent = Question.objects.create(user=cls.author, question_text='Göç haritası')
        cls.answer = Answer.objects.create(question=cls.topic, user=cls.author, answer_text='Uzak diyarlar')
        cls.detail = reverse('question_detail', args=[cls.topic.slug])

    def setUp(self):
        self.client.force_login(self.reader)

    def test_relationship_actions_on_both_pages(self):
        single = reverse('single_answer', args=[self.topic.slug, self.answer.pk])
        add = reverse('add_subquestion', args=[self.topic.slug])
        parent = reverse('question_detail', args=[self.parent.slug])
        QuestionRelationship.objects.create(user=self.reader, child=self.topic, parent=self.parent)
        for url in (self.detail, single):
            with self.subTest(url=url):
                dom = html.fromstring(self.client.get(url).content.decode())
                links = dom.xpath('//div[contains(@class,"mobile-panel-right")]//div[@class="topic-navigation"]/a/@href')
                self.assertEqual(links, [add, parent])
                self.assertFalse(dom.xpath('//*[@id="linkExistingQuestionModal"]//a'))
                self.assertTrue(dom.xpath('//button[@aria-label="Üst başlık ekle"]'))
                self.assertTrue(dom.xpath('//button[@aria-label="Üst başlıktan ayır"]'))
                self.assertEqual(dom.xpath('//*[@id="unlinkParentsModal"]//@data-unlink-url'),
                                 [reverse('unlink_from_parent', args=[self.topic.slug, self.parent.pk])])

    def test_other_readers_links_remain_navigable_but_not_removable(self):
        QuestionRelationship.objects.create(user=self.author, child=self.topic, parent=self.parent)
        response = self.client.get(self.detail)
        self.assertContains(response, 'Üst başlığa git')
        self.assertNotContains(response, 'aria-label="Üst başlıktan ayır"')
        self.assertNotContains(response, 'data-unlink-url=')

    def test_lookup_excludes_self_and_existing_link(self):
        url = reverse('search_questions_for_linking')
        params = {'q': 'Göç', 'parent_id': self.topic.pk}
        result = self.client.get(url, params).json()['results']
        self.assertEqual(result, [{'id': self.parent.pk, 'text': self.parent.question_text, 'answer_count': 0}])
        Answer.objects.create(question=self.topic, user=self.reader, answer_text='Geldi')
        link = reverse('add_existing_subquestion', args=[self.topic.slug])
        self.assertTrue(self.client.post(link, {'subquestion_id': self.parent.pk}).json()['success'])
        self.assertEqual(self.client.get(url, params).json()['results'], [])

    def test_followed_filter_matches_full_page_and_ajax(self):
        Answer.objects.create(question=self.topic, user=self.reader, answer_text='Diğer yanıt')
        for url in (self.detail, reverse('filter_answers', args=[self.topic.slug])):
            with self.subTest(url=url):
                response = self.client.get(url, {'followed': 'on'})
                self.assertContains(response, 'Uzak diyarlar')
                self.assertNotContains(response, 'Diğer yanıt')

    def test_guest_cannot_use_personal_controls(self):
        self.client.logout()
        response = self.client.get(self.detail, {'my_answers': 'on', 'followed': 'on'})
        self.assertContains(response, 'Uzak diyarlar')
        self.assertNotContains(response, 'id="myAnswersCheck"')
        self.assertNotContains(response, 'class="topic-tools"')

    def assert_map_icon(self, topic, answer, expected):
        url = reverse('question_map') + f'?question_id={topic.pk}'
        for page in (reverse('question_detail', args=[topic.slug]),
                     reverse('single_answer', args=[topic.slug, answer.pk])):
            with self.subTest(page=page, expected=expected):
                dom = html.fromstring(self.client.get(page).content.decode())
                self.assertEqual(dom.xpath('//h1//a[@title="Haritada Gör"]/@href'), [url] if expected else [])
                self.assertFalse(dom.xpath('//button[@aria-label="Üst başlıktan ayır"]'))

    def test_map_membership_is_public_but_link_ownership_is_not_shared(self):
        self.assert_map_icon(self.topic, self.answer, False)
        parent_answer = Answer.objects.create(question=self.parent, user=self.author, answer_text='Yol')
        QuestionRelationship.objects.create(user=self.author, child=self.topic, parent=self.parent)
        self.assert_map_icon(self.topic, self.answer, True)
        self.assert_map_icon(self.parent, parent_answer, True)
        self.client.logout()
        self.assert_map_icon(self.topic, self.answer, True)

    def test_standalone_starting_topic_keeps_map_icon(self):
        StartingQuestion.objects.create(question=self.topic, user=self.author)
        self.assert_map_icon(self.topic, self.answer, True)

import json

from django.template.loader import get_template
from django.test import SimpleTestCase
from django.test import RequestFactory
from django.urls import reverse

from apps.landing_page.forms import ContactForm


class ChatbotReplyTests(SimpleTestCase):
    def test_homepage_renders_the_contact_section_and_chat_widget(self):
        request = RequestFactory().get('/')
        html = get_template('landing_page/index.html').render(
            {
                'request': request,
                'products': [],
                'bundled_plans': [],
                'form': ContactForm(),
            }
        )

        self.assertIn('id="contact"', html)
        self.assertIn('mc-chat-panel', html)
        self.assertNotIn('Phone number', html)

    def test_reply_returns_course_guidance(self):
        response = self.client.post(
            reverse('chatbot:reply'),
            data=json.dumps({'message': 'Which course is good for a beginner?'}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('programming foundations path', response.json()['reply'])

    def test_reply_rejects_an_empty_message(self):
        response = self.client.post(
            reverse('chatbot:reply'),
            data=json.dumps({'message': '   '}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'Please enter a question.')
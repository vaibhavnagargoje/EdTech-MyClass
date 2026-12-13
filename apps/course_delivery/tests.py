from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from Edtech.test_helpers import give_access, make_course, make_user

from .models import CourseResource, CourseSession


class VideoLinkTests(SimpleTestCase):
    def test_links_that_can_play_in_the_page(self):
        youtube = 'https://www.youtube-nocookie.com/embed/abc123'
        for link, expected in {
            'https://www.youtube.com/watch?v=abc123&t=5': youtube,
            'https://m.youtube.com/watch?v=abc123': youtube,
            'https://youtu.be/abc123?si=x': youtube,
            'https://www.youtube.com/embed/abc123': youtube,
            'https://www.youtube.com/shorts/abc123': youtube,
            'https://www.youtube.com/live/abc123': youtube,
            'https://vimeo.com/123456': 'https://player.vimeo.com/video/123456',
            'https://example.com/video.mp4': '',
            'https://notyoutube.com/watch?v=abc123': '',
            '': '',
            None: '',
        }.items():
            with self.subTest(link=link):
                self.assertEqual(CourseResource(video_url=link).embed_url, expected)


class LessonPageTests(TestCase):
    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        now = timezone.now()
        self.session = CourseSession.objects.create(
            product=self.course, title='Loops', start_time=now - timedelta(minutes=5),
            end_time=now + timedelta(hours=1), meeting_link='https://meet.example.com/room',
        )
        self.video = CourseResource.objects.create(
            product=self.course, title='Intro video', resource_type='video', video_url='https://youtu.be/abc123'
        )
        self.session_url = reverse('dashboard:course_delivery:session_detail', args=[self.session.id])
        self.video_url = reverse('dashboard:course_delivery:resource_detail', args=[self.video.id])

    def test_student_can_join_and_watch(self):
        self.client.force_login(self.student)
        self.assertContains(self.client.get(self.session_url), 'https://meet.example.com/room')
        self.assertContains(self.client.get(self.video_url), 'https://www.youtube-nocookie.com/embed/abc123')

    def test_other_people_cannot(self):
        self.client.force_login(make_user('other@example.com'))
        for url in (self.session_url, self.video_url):
            page = self.client.get(url)
            self.assertContains(page, 'You do not have access', status_code=403)
            self.assertNotContains(page, 'meet.example.com', status_code=403)

    def test_lesson_for_one_student_only(self):
        self.session.specific_users.add(make_user('other@example.com'))
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.session_url).status_code, 403)

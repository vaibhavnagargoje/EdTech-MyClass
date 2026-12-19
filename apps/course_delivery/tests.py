import shutil
import tempfile
from datetime import datetime, timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from Edtech.local_media import serve_media
from Edtech.test_helpers import give_access, make_course, make_user

from .models import Assignment, CourseResource, CourseSession, Doubt, Module, Submission
from .progress import CourseContent


def page_url(name, *args):
    return reverse(f'dashboard:course_delivery:{name}', args=args)


def add_class(course, title='Loops', hours=-3, **extra):
    """Add a one hour class that starts `hours` from now. The default is a finished class."""
    start = timezone.now() + timedelta(hours=hours)
    return CourseSession.objects.create(
        product=course, title=title, start_time=start, end_time=start + timedelta(hours=1),
        **{'meeting_link': 'https://meet.example.com/room', **extra},
    )


def add_recording(course, title='Old batch: loops', **extra):
    """Add a lecture that was never a live class here: no date, only a video."""
    return CourseSession.objects.create(
        product=course, title=title, **{'recording_url': 'https://youtu.be/abc123', **extra}
    )


def use_temporary_folders(test):
    """Uploaded test files go to a temporary folder, not to the real media folder."""
    folder = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    settings = override_settings(MEDIA_ROOT=folder)
    settings.enable()
    test.addCleanup(settings.disable)


def as_teacher(test):
    test.client.force_login(make_user('teacher@example.com', is_staff=True, is_superuser=True))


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
                self.assertEqual(CourseSession(recording_url=link).embed_url, expected)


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
        self.video = add_recording(self.course, 'Intro video')
        self.session_url = self.session.get_absolute_url()
        self.video_url = self.video.get_absolute_url()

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


class ProgressTests(TestCase):
    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        # Created in the wrong order on purpose: display_order decides.
        self.advanced = Module.objects.create(product=self.course, title='Advanced', display_order=2)
        self.basics = Module.objects.create(product=self.course, title='Basics', display_order=1)
        self.client.force_login(self.student)

    def add_notes(self, title, **extra):
        return CourseResource.objects.create(product=self.course, title=title, **extra)

    def content(self):
        return CourseContent(self.student, self.course)

    def test_percent_and_next_lesson(self):
        recording = add_class(self.course, module=self.basics, recording_url='https://youtu.be/abc')
        notes = self.add_notes('Notes', module=self.basics)
        task = Assignment.objects.create(product=self.course, module=self.advanced, title='Build', instructions='x')
        loose = self.add_notes('Loose notes')
        # None of these can be finished, so they do not count.
        add_class(self.course, 'No recording', module=self.basics)
        add_class(self.course, 'Tomorrow', hours=24, module=self.basics)

        content = self.content()
        self.assertEqual([g.title for g in content.modules], ['Basics', 'Advanced', 'Other'])
        self.assertEqual(content.lessons, [recording, notes, task, loose])
        self.assertEqual((content.percent, content.next_lesson), (0, recording))

        self.client.post(page_url('session_done', recording.id))
        content = self.content()
        self.assertEqual((content.percent, content.next_lesson), (25, notes))
        self.assertEqual([g.percent for g in content.modules], [50, 0, 0])

        self.client.post(page_url('resource_done', notes.id))
        self.client.post(page_url('resource_done', loose.id))
        Submission.objects.create(assignment=task, student=self.student, link='https://example.com')
        content = self.content()
        self.assertEqual((content.percent, content.next_lesson), (100, None))
        self.assertContains(self.client.get(reverse('dashboard:dashboard')), 'All lessons done')

    def test_empty_module_has_no_percent(self):
        self.assertEqual([g.percent for g in self.content().modules], [None, None])
        self.assertIsNone(self.content().percent)
        self.assertContains(self.client.get(page_url('module_detail', self.basics.id)), 'Nothing here yet')

    def test_done_can_be_undone_and_repeated(self):
        notes = self.add_notes('Notes')
        url = page_url('resource_done', notes.id)
        for done, expected in (('1', 1), ('1', 1), ('0', 0), ('0', 0)):
            self.assertRedirects(self.client.post(url, {'done': done}), notes.get_absolute_url())
            self.assertEqual(notes.completed_by.count(), expected)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_progress_is_personal(self):
        notes = self.add_notes('Notes')
        notes.completed_by.add(make_user('other@example.com'))
        self.assertEqual(self.content().percent, 0)

    def test_only_a_recording_can_be_done(self):
        for session in (add_class(self.course), add_class(self.course, hours=5, recording_url='https://youtu.be/a')):
            self.assertEqual(self.client.post(page_url('session_done', session.id)).status_code, 404)

    def test_lesson_for_another_student_does_not_count(self):
        private = self.add_notes('Private')
        private.specific_users.add(make_user('other@example.com'))
        self.add_notes('Mine').specific_users.add(self.student)
        self.assertEqual([lesson.title for lesson in self.content().lessons], ['Mine'])

    def test_queries_do_not_grow_with_the_course(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.client.get(reverse('dashboard:dashboard'))
            return len(queries)

        self.add_notes('First', module=self.basics)
        add_class(self.course, module=self.basics, recording_url='https://youtu.be/abc')
        before = count()
        for n in range(8):
            self.add_notes(f'Notes {n}', module=self.advanced)
            add_class(self.course, module=self.advanced, recording_url='https://youtu.be/abc')
            add_class(self.course, hours=5 + n, module=self.advanced)
            Assignment.objects.create(product=self.course, module=self.basics, title=f'Task {n}', instructions='x')
        self.assertEqual(count(), before)

    def test_module_of_another_course_is_refused(self):
        wrong = Module.objects.create(product=make_course('django'), title='Views')
        with self.assertRaises(ValidationError) as caught:
            CourseResource(product=self.course, module=wrong, title='Notes').full_clean()
        self.assertIn('module', caught.exception.message_dict)

    def test_notes_page_has_notes_and_no_lectures(self):
        self.add_notes('Reading', module=self.basics)
        add_recording(self.course, 'Watching', module=self.basics)
        page = self.client.get(page_url('materials'))
        self.assertContains(page, 'Reading')
        self.assertNotContains(page, '<strong>Watching')

    def test_pictures(self):
        youtube = 'https://i.ytimg.com/vi/abc123/mqdefault.jpg'
        recorded = add_class(self.course, 'Recorded', recording_url='https://youtu.be/abc123')
        planned = add_class(self.course, 'Planned', hours=5, recording_url='https://youtu.be/abc123')
        old = add_recording(self.course, recording_url='https://www.youtube.com/watch?v=abc123')
        self.assertEqual([recorded.thumbnail_url, planned.thumbnail_url, old.thumbnail_url], [youtube, '', youtube])
        self.assertContains(self.client.get(page_url('other_lessons')), youtube, count=2)

        old.delete()
        planned.thumbnail = recorded.thumbnail = 'lesson_thumbnails/mine.jpg'
        planned.save()
        recorded.save()
        page = self.client.get(page_url('other_lessons'))
        self.assertContains(page, '/media/lesson_thumbnails/mine.jpg', count=2)
        self.assertNotContains(page, youtube)

    def test_recording_plays_in_the_page(self):
        session = add_class(self.course, recording_url='https://youtu.be/abc123')
        self.assertContains(self.client.get(session.get_absolute_url()), 'youtube-nocookie.com/embed/abc123')


class AccessTests(TestCase):
    """Every new page and button, opened by people who must not get in."""

    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.module = Module.objects.create(product=self.course, title='Secret module')
        self.task = Assignment.objects.create(product=self.course, title='Secret task', instructions='x')
        self.notes = CourseResource.objects.create(product=self.course, title='Secret notes')
        self.recording = add_class(self.course, recording_url='https://youtu.be/abc')
        self.course_pages = [
            page_url(name) for name in ('classes', 'materials', 'assignments', 'tests', 'doubts', 'other_lessons')
        ]

    def test_visitor_is_asked_to_sign_in(self):
        for url in [*self.course_pages, page_url('schedule'), self.module.get_absolute_url(), self.task.get_absolute_url()]:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), f'{reverse("user:login")}?next={url}')

    def test_user_without_the_course(self):
        self.client.force_login(make_user('other@example.com'))
        for url in self.course_pages:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), reverse('dashboard:dashboard'))
        self.assertNotContains(self.client.get(page_url('schedule')), 'Loops')

        for item in (self.module, self.task, self.notes, self.recording):
            with self.subTest(item=item):
                self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 403)
        for url in (page_url('resource_done', self.notes.id), page_url('session_done', self.recording.id)):
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(
            self.client.post(self.task.get_absolute_url(), {'link': 'https://example.com'}).status_code, 403
        )
        self.assertFalse(Submission.objects.exists())
        self.assertFalse(self.notes.completed_by.exists())

    def test_every_page_opens_for_the_student(self):
        self.client.force_login(self.student)
        items = (self.module, self.task, self.notes, self.recording)
        for url in [*self.course_pages, page_url('schedule'), *(item.get_absolute_url() for item in items)]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_course_pages_link_to_each_other(self):
        self.client.force_login(self.student)
        names = ('classes', 'materials', 'assignments', 'tests', 'doubts')
        for current in names:
            with self.subTest(page=current):
                page = self.client.get(page_url(current))
                for name in names:
                    self.assertContains(page, f'href="{page_url(name)}"')
                self.assertContains(page, f'href="{page_url(current)}" class="is-active"')
                # The bar also leads back to the modules, and live classes come first.
                text = page.content.decode()
                self.assertLess(text.index('>Live<'), text.index(f'href="{reverse("dashboard:dashboard")}" >Modules<'))

    def test_modules_and_lessons_are_pages_of_their_own(self):
        """No blue card, no bar of sections and no progress bar: only a way back, the title and the lesson."""
        self.client.force_login(self.student)
        home = f'{reverse("dashboard:dashboard")}?course={self.course.id}'
        module = self.module.get_absolute_url()
        for lesson in (self.task, self.notes, self.recording):
            lesson.module = self.module
            lesson.save()
        for item, back in (
            (self.module, home), (self.recording, f'{module}?tab=lectures'),
            (self.notes, f'{module}?tab=notes'), (self.task, f'{module}?tab=assignments'),
        ):
            with self.subTest(item=item):
                page = self.client.get(item.get_absolute_url())
                for part in ('app-hero', 'aria-label="Course sections"', 'app-progress', '% complete'):
                    self.assertNotContains(page, part)
                self.assertContains(page, '<h1', count=1)
                self.assertContains(page, f'<a href="{back}" class="app-page-back"')
                self.assertContains(page, f'<a href="{home}">Course python</a>')
        self.assertNotContains(self.client.get(page_url('schedule')), 'aria-label="Course sections"')

    def test_lesson_shows_the_rest_of_its_module(self):
        self.client.force_login(self.student)
        for lesson in (self.task, self.notes):
            lesson.module = self.module
            lesson.save()
        self.notes.completed_by.add(self.student)
        hidden = CourseResource.objects.create(product=self.course, module=self.module, title='Not for you')
        hidden.specific_users.add(make_user('chosen@example.com'))

        page = self.client.get(self.task.get_absolute_url())
        self.assertContains(page, 'In this module')
        self.assertContains(page, f'<a href="{self.task.get_absolute_url()}" class="app-side-lesson" aria-current="page">')
        self.assertContains(page, f'<a href="{self.notes.get_absolute_url()}" class="app-side-lesson" >')
        self.assertContains(page, 'Notes &middot; Done')
        self.assertNotContains(page, 'Not for you')
        self.assertNotContains(page, f'href="{self.recording.get_absolute_url()}"')

        # A lesson in no module has the other loose lessons around it.
        page = self.client.get(self.recording.get_absolute_url())
        self.assertContains(page, f'href="{page_url("other_lessons")}?tab=lectures"')

    def test_public_lesson_without_the_course(self):
        self.recording.is_public = True
        self.recording.save()
        self.client.force_login(make_user('other@example.com'))
        page = self.client.get(self.recording.get_absolute_url())
        self.assertContains(page, f'<a href="{reverse("dashboard:dashboard")}" class="app-page-back"')
        self.assertNotContains(page, 'In this module')
        self.assertNotContains(page, 'Secret')

    def test_course_card_is_above_the_bar_in_every_section(self):
        self.client.force_login(self.student)
        give_access(self.student, make_course('django'))
        sections = [page_url(name) for name in ('classes', 'materials', 'assignments', 'tests', 'doubts')]
        for url in (reverse('dashboard:dashboard'), *sections):
            with self.subTest(url=url):
                page = self.client.get(url, {'course': self.course.id})
                self.assertContains(page, 'class="app-hero"', count=1)
                self.assertContains(page, '<h1', count=1)
                for words in ('Access until', '% complete', 'id="courseSelect"'):
                    self.assertContains(page, words)
                text = page.content.decode()
                self.assertLess(text.index('class="app-hero"'), text.index('aria-label="Course sections"'))

    def test_ended_access(self):
        self.client.force_login(self.student)
        self.student.subscriptions.update(expiry_date=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get(self.task.get_absolute_url()).status_code, 403)
        self.assertEqual(self.client.get(self.module.get_absolute_url()).status_code, 403)


class ScheduleTests(TestCase):
    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.client.force_login(self.student)
        self.url = page_url('schedule')

    def add_class_at(self, title, *when):
        start = timezone.make_aware(datetime(*when))
        return CourseSession.objects.create(
            product=self.course, title=title, start_time=start, end_time=start + timedelta(hours=1),
            meeting_link='https://meet.example.com/room',
        )

    def test_week_uses_local_days(self):
        year = timezone.localdate().year
        monday = datetime(year, 6, 15) - timedelta(days=datetime(year, 6, 15).weekday())
        sunday = monday + timedelta(days=6)
        before = monday - timedelta(days=1)
        # 00:30 in India is still the day before in UTC.
        self.add_class_at('Early Monday', monday.year, monday.month, monday.day, 0, 30)
        self.add_class_at('Late Sunday', sunday.year, sunday.month, sunday.day, 23, 30)
        self.add_class_at('Week before', before.year, before.month, before.day, 23, 30)

        page = self.client.get(self.url, {'week': (monday + timedelta(days=3)).date().isoformat()})
        days = page.context['days']
        self.assertEqual([s.title for s in days[0]['sessions']], ['Early Monday'])
        self.assertEqual([s.title for s in days[6]['sessions']], ['Late Sunday'])
        self.assertNotContains(page, 'Week before')
        self.assertContains(page, 'This week')

    def test_week_without_classes(self):
        self.assertContains(self.client.get(self.url), 'No classes this week')
        add_class(self.course, 'Python class', hours=0)
        self.assertNotContains(self.client.get(self.url), 'No classes this week')

    def test_bad_dates_show_this_week(self):
        for week in ('', 'abc', '2026-02-31', '0001-01-01', '9999-12-31'):
            with self.subTest(week=week):
                page = self.client.get(self.url, {'week': week})
                self.assertEqual(page.status_code, 200)
                self.assertTrue(page.context['is_this_week'])

    def test_shows_all_courses(self):
        second = make_course('django')
        give_access(self.student, second)
        add_class(self.course, 'Python class', hours=0)
        add_class(second, 'Django class', hours=0)
        page = self.client.get(self.url)
        self.assertContains(page, 'Python class')
        self.assertContains(page, 'Django class')


class AssignmentTests(TestCase):
    def setUp(self):
        use_temporary_folders(self)
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.task = Assignment.objects.create(
            product=self.course, title='Build a game', instructions='Use loops', max_marks=20
        )
        self.url = self.task.get_absolute_url()
        self.client.force_login(self.student)

    def test_hand_in_change_and_lock(self):
        self.assertRedirects(self.client.post(self.url, {'link': 'https://github.com/asha/one'}), self.url)
        self.assertRedirects(self.client.post(self.url, {'link': 'https://github.com/asha/two'}), self.url)
        work = Submission.objects.get()
        self.assertEqual((work.student, work.link), (self.student, 'https://github.com/asha/two'))
        self.assertContains(self.client.get(page_url('assignments')), 'Waiting for marks')

        work.marks, work.feedback = 0, 'Try again with a list'
        work.save()
        page = self.client.get(self.url)
        self.assertContains(page, '0 / 20')
        self.assertContains(page, 'Try again with a list')
        self.assertNotContains(page, 'Change your work')

        page = self.client.post(self.url, {'link': 'https://github.com/asha/three'}, follow=True)
        self.assertContains(page, 'already marked')
        work.refresh_from_db()
        self.assertEqual(work.link, 'https://github.com/asha/two')

    def test_upload(self):
        file = SimpleUploadedFile('game.py', b'print("hi")')
        self.assertRedirects(self.client.post(self.url, {'file': file}), self.url)
        saved = Submission.objects.get().file.name
        self.assertRegex(saved, r'^submissions/[0-9a-f]{32}/game\.py$')

        # Saving only a new note keeps the file.
        self.assertRedirects(self.client.post(self.url, {'note': 'Please check'}), self.url)
        work = Submission.objects.get()
        self.assertEqual((work.file.name, work.note), (saved, 'Please check'))

    def test_refused_work(self):
        for data, message in (
            ({}, 'Add a link or a file'),
            ({'link': 'javascript:alert(1)'}, 'valid URL'),
            ({'file': SimpleUploadedFile('page.html', b'<script></script>')}, 'not allowed'),
            ({'file': SimpleUploadedFile('picture.svg', b'<svg/>')}, 'not allowed'),
        ):
            with self.subTest(data=data):
                self.assertContains(self.client.post(self.url, data), message)
        with mock.patch('apps.course_delivery.forms.MAX_SUBMISSION_SIZE', 5):
            page = self.client.post(self.url, {'file': SimpleUploadedFile('big.txt', b'123456')})
        self.assertContains(page, 'under 10 MB')
        self.assertFalse(Submission.objects.exists())

    def test_late_work(self):
        self.task.due_date = timezone.now() - timedelta(hours=1)
        self.task.save()
        self.assertContains(self.client.get(page_url('assignments')), 'Overdue')
        self.client.post(self.url, {'link': 'https://github.com/asha/one'})
        page = self.client.get(page_url('assignments'))
        self.assertContains(page, 'Late')
        self.assertNotContains(page, 'Overdue')

    def test_students_do_not_see_each_other(self):
        other = make_user('other@example.com')
        Submission.objects.create(assignment=self.task, student=other, link='https://github.com/other/secret')
        page = self.client.get(self.url)
        self.assertNotContains(page, 'github.com/other/secret')
        self.assertContains(page, 'Hand in your work')

    def test_marks_cannot_be_above_the_maximum(self):
        work = Submission(assignment=self.task, student=self.student, link='https://example.com', marks=21)
        with self.assertRaises(ValidationError):
            work.full_clean()
        work.marks = 20
        work.full_clean()


class DoubtTests(TestCase):
    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.client.force_login(self.student)
        self.url = page_url('doubts')

    def test_ask_and_read_the_reply(self):
        module = Module.objects.create(product=self.course, title='Basics')
        self.assertRedirects(self.client.post(self.url, {'question': 'Why <b>this</b>?', 'module': module.id}), self.url)
        doubt = Doubt.objects.get()
        self.assertEqual((doubt.student, doubt.product, doubt.module), (self.student, self.course, module))
        page = self.client.get(self.url)
        self.assertContains(page, 'Waiting for reply')
        self.assertContains(page, 'Why &lt;b&gt;this&lt;/b&gt;?')

        doubt.answer = 'Because of the loop'
        doubt.save()
        self.assertIsNotNone(doubt.answered_at)
        self.assertContains(self.client.get(self.url), 'Because of the loop')

        # A question about the whole course needs no module, also in a course with modules.
        self.assertRedirects(self.client.post(self.url, {'question': 'When is the exam?'}), self.url)
        self.assertIsNone(Doubt.objects.get(question='When is the exam?').module)

    def test_question_goes_to_the_course_of_the_form(self):
        second = make_course('django')
        give_access(self.student, second)
        self.client.get(self.url, {'course': second.id})
        self.client.post(f'{self.url}?course={self.course.id}', {'question': 'About Python'})
        self.assertEqual(Doubt.objects.get().product, self.course)

    def test_refused_questions(self):
        wrong = Module.objects.create(product=make_course('django'), title='Views')
        for data in ({'question': ''}, {'question': 'x' * 2001}, {'question': 'Hi', 'module': wrong.id}):
            with self.subTest(data=str(data)[:40]):
                self.assertEqual(self.client.post(self.url, data).status_code, 200)
        self.assertFalse(Doubt.objects.exists())

    def test_doubts_are_private(self):
        other = make_user('other@example.com')
        give_access(other, self.course)
        Doubt.objects.create(student=other, product=self.course, question='My private question')
        self.assertNotContains(self.client.get(self.url), 'My private question')


class AdminTests(TestCase):
    def test_teacher_can_mark_and_reply(self):
        student = make_user()
        course = make_course()
        give_access(student, course)
        task = Assignment.objects.create(product=course, title='Build', instructions='x', max_marks=10)
        work = Submission.objects.create(assignment=task, student=student, link='https://example.com/work')
        doubt = Doubt.objects.create(student=student, product=course, question='Why?')
        as_teacher(self)

        work_list = reverse('admin:course_delivery_submission_changelist')
        doubt_list = reverse('admin:course_delivery_doubt_changelist')
        self.assertContains(self.client.get(work_list, {'status': 'waiting'}), 'asha@example.com')
        self.assertContains(self.client.get(doubt_list, {'status': 'waiting'}), 'Why?')

        work_page = reverse('admin:course_delivery_submission_change', args=[work.id])
        self.assertContains(self.client.post(work_page, {'marks': 11}), 'highest mark')
        self.assertRedirects(self.client.post(work_page, {'marks': 9, 'link': 'https://changed.example.com'}), work_list)
        work.refresh_from_db()
        self.assertEqual((work.marks, work.link), (9, 'https://example.com/work'))

        doubt_page = reverse('admin:course_delivery_doubt_change', args=[doubt.id])
        self.assertRedirects(self.client.post(doubt_page, {'answer': 'Because'}), doubt_list)
        self.assertNotContains(self.client.get(work_list, {'status': 'waiting'}), 'asha@example.com')
        self.assertNotContains(self.client.get(doubt_list, {'status': 'waiting'}), 'Why?')

    def test_every_admin_page_opens(self):
        as_teacher(self)
        for name in ('module', 'coursesession', 'courseresource', 'assignment', 'announcement'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(f'admin:course_delivery_{name}_changelist')).status_code, 200)
                self.assertEqual(self.client.get(reverse(f'admin:course_delivery_{name}_add')).status_code, 200)
        # Courses are made under Products. "Course content" only shows them.
        self.assertEqual(self.client.get(reverse('admin:course_delivery_courseoutline_changelist')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:course_delivery_courseoutline_add')).status_code, 403)


class ClassNotesTests(TestCase):
    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.basics = Module.objects.create(product=self.course, title='Basics')
        self.loops = add_class(self.course, 'Loops class', module=self.basics)
        self.client.force_login(self.student)

    def test_notes_show_on_the_class_and_in_study_material(self):
        notes = CourseResource.objects.create(title='Loop notes', session=self.loops)
        CourseResource.objects.create(product=self.course, module=self.basics, title='Cheat sheet')
        # Course and module come from the class.
        self.assertEqual((notes.product, notes.module), (self.course, self.basics))

        class_page = self.client.get(page_url('session_detail', self.loops.id))
        self.assertContains(class_page, 'Notes and files for this lecture')
        self.assertContains(class_page, 'Loop notes')
        self.assertEqual(class_page.context['notes'], [notes])

        materials = self.client.get(page_url('materials')).content.decode()
        self.assertIn('Loops class', materials)
        self.assertIn('More notes', materials)
        self.assertLess(materials.index('Loop notes'), materials.index('More notes'))
        self.assertLess(materials.index('More notes'), materials.index('<strong>Cheat sheet'))

        self.assertContains(self.client.get(page_url('resource_detail', notes.id)), 'For the lecture')

    def test_class_without_notes(self):
        page = self.client.get(page_url('session_detail', self.loops.id))
        self.assertNotContains(page, 'Notes and files for this lecture')

    def test_notes_for_one_student_stay_private(self):
        notes = CourseResource.objects.create(title='Private notes', session=self.loops)
        notes.specific_users.add(make_user('other@example.com'))
        self.assertNotContains(self.client.get(page_url('session_detail', self.loops.id)), 'Private notes')

    def test_notes_follow_their_lecture(self):
        advanced = Module.objects.create(product=self.course, title='Advanced')
        # Whatever course and module the teacher picked, the lecture decides.
        notes = CourseResource(product=make_course('django'), module=advanced, session=self.loops, title='Notes')
        notes.full_clean()
        notes.save()
        self.assertEqual((notes.product, notes.module), (self.course, self.basics))

        # A lecture that moves to another module takes its notes along.
        self.loops.module = advanced
        self.loops.save()
        notes.refresh_from_db()
        self.assertEqual(notes.module, advanced)

    def test_teacher_adds_notes_on_the_class_page(self):
        as_teacher(self)
        page_url_ = reverse('admin:course_delivery_coursesession_change', args=[self.loops.id])
        self.assertContains(self.client.get(page_url_), 'Notes and files for this lecture')
        start = timezone.localtime(self.loops.start_time)
        end = timezone.localtime(self.loops.end_time)
        prefix = 'materials'
        response = self.client.post(page_url_, {
            'product': self.course.id, 'module': self.basics.id, 'title': 'Loops class', 'description': '',
            'display_order': 0,
            'start_time_0': start.strftime('%Y-%m-%d'), 'start_time_1': start.strftime('%H:%M:%S'),
            'end_time_0': end.strftime('%Y-%m-%d'), 'end_time_1': end.strftime('%H:%M:%S'),
            'meeting_platform': 'zoom', 'meeting_link': 'https://meet.example.com/room', 'recording_url': '',
            f'{prefix}-TOTAL_FORMS': 1, f'{prefix}-INITIAL_FORMS': 0,
            f'{prefix}-0-title': 'Loop notes',
            f'{prefix}-0-content': 'for i in range(3)', f'{prefix}-0-display_order': 0,
        })
        self.assertEqual(response.status_code, 302, response.content[:3000])
        notes = CourseResource.objects.get(title='Loop notes')
        self.assertEqual((notes.session, notes.product, notes.module), (self.loops, self.course, self.basics))


class LectureTests(TestCase):
    """One lecture from planned live class to watched recording, and lectures that are only a video."""

    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.basics = Module.objects.create(product=self.course, title='Basics')
        self.client.force_login(self.student)

    def move_to_the_past(self, lecture):
        lecture.start_time -= timedelta(days=1)
        lecture.end_time -= timedelta(days=1)
        lecture.save()

    def test_live_class_becomes_a_recorded_lecture(self):
        lecture = add_class(self.course, 'Variables', hours=2, module=self.basics)
        url = lecture.get_absolute_url()
        done = page_url('session_done', lecture.id)

        page = self.client.get(url)
        self.assertContains(page, 'Upcoming')
        self.assertContains(page, 'https://meet.example.com/room')

        self.move_to_the_past(lecture)
        self.assertContains(self.client.get(url), 'The recording is not available yet')
        self.assertContains(self.client.get(self.basics.get_absolute_url()), 'No recording yet')
        self.assertEqual(self.client.post(done).status_code, 404)
        self.assertEqual(lecture.state, 'Needs recording')

        # The teacher adds the recording to the same lecture.
        lecture.recording_url = 'https://youtu.be/abc123'
        lecture.save()
        page = self.client.get(url)
        self.assertContains(page, 'youtube-nocookie.com/embed/abc123')
        self.assertNotContains(page, 'meet.example.com')
        self.assertEqual(lecture.state, 'Recorded')
        self.assertRedirects(self.client.post(done), url)
        self.assertContains(self.client.get(self.basics.get_absolute_url()), 'Done')

    def test_upcoming_class_without_a_link(self):
        lecture = add_class(self.course, hours=2, module=self.basics, meeting_link='')
        self.assertContains(self.client.get(lecture.get_absolute_url()), 'The link to join will be added')
        self.assertNotContains(self.client.get(reverse('dashboard:dashboard')), 'Join class')

    def test_recorded_lecture_has_no_date(self):
        old = add_recording(self.course, 'Old batch: loops', module=self.basics)
        self.assertEqual(
            (str(old), old.status, old.state, old.end_time), ('Old batch: loops', 'Completed', 'Recorded', None)
        )

        page = self.client.get(old.get_absolute_url())
        self.assertContains(page, 'Recorded lecture')
        self.assertContains(page, 'youtube-nocookie.com/embed/abc123')
        self.assertContains(self.client.get(self.basics.get_absolute_url()), 'Old batch: loops')
        self.assertNotContains(self.client.get(page_url('classes')), '<strong>Old batch: loops')
        self.assertNotContains(self.client.get(page_url('schedule')), 'Old batch: loops')

        # It counts for the progress like every other lecture with a video.
        self.assertEqual(CourseContent(self.student, self.course).percent, 0)
        self.assertRedirects(self.client.post(page_url('session_done', old.id)), old.get_absolute_url())
        self.assertEqual(CourseContent(self.student, self.course).percent, 100)

    def test_order_in_a_module(self):
        second = add_class(self.course, 'Second', hours=-3, module=self.basics)
        first = add_class(self.course, 'First', hours=-30, module=self.basics)
        coming = add_class(self.course, 'Coming', hours=5, module=self.basics)
        intro = add_recording(self.course, 'Intro', module=self.basics, display_order=-1)
        content = CourseContent(self.student, self.course)
        self.assertEqual(content.modules[0].sessions, [intro, first, second, coming])
        self.assertEqual(content.upcoming, [coming])

    def test_live_classes_page_has_no_recordings(self):
        add_class(self.course, 'Finished class', hours=-30, module=self.basics, recording_url='https://youtu.be/abc')
        page = self.client.get(page_url('classes'))
        self.assertNotContains(page, '<strong>Finished class')
        self.assertContains(page, 'No class is planned right now.')
        self.assertContains(self.client.get(self.basics.get_absolute_url()), '<strong>Finished class')

        add_class(self.course, 'Running class', hours=-0.5, module=self.basics)
        self.assertContains(self.client.get(page_url('classes')), 'No other class is planned right now.')
        add_class(self.course, 'Next class', hours=5, module=self.basics)
        page = self.client.get(page_url('classes'))
        self.assertContains(page, 'Running class')
        self.assertContains(page, 'Next class')

    def test_notes_of_lectures_with_and_without_a_date(self):
        lectures = [
            add_recording(self.course, 'No date', module=self.basics),
            add_class(self.course, 'With date', hours=-30, module=self.basics),
        ]
        for lecture in lectures:
            CourseResource.objects.create(session=lecture, title=f'Notes: {lecture.title}', content='Text')
        for url in (page_url('materials'), self.basics.get_absolute_url() + '?tab=notes'):
            text = self.client.get(url).content.decode()
            self.assertLess(text.index('Notes: With date'), text.index('Notes: No date'))

    def test_what_a_lecture_needs(self):
        now = timezone.now()

        def problems(**fields):
            try:
                CourseSession(**{'module': self.basics, 'title': 'Loops', **fields}).full_clean()
            except ValidationError as error:
                return sorted(error.message_dict)
            return []

        self.assertEqual(problems(), ['__all__'])  # no date and no video
        self.assertEqual(problems(recording_url='https://youtu.be/abc'), [])
        self.assertEqual(problems(start_time=now), [])
        self.assertEqual(problems(end_time=now), ['start_time'])
        self.assertEqual(problems(start_time=now, end_time=now - timedelta(hours=1)), ['end_time'])
        self.assertEqual(
            problems(recording_url='https://youtu.be/abc', recording_file='recordings/loops.mp4'), ['recording_file']
        )
        self.assertEqual(problems(start_time=now, recording_file='recordings/loops.zip'), ['recording_file'])
        # A course with modules: every lesson is in one of them.
        self.assertEqual(problems(module=None, product=self.course, start_time=now), ['module'])
        self.assertEqual(problems(module=None, start_time=now), ['__all__'])
        self.assertEqual(problems(module=None, product=make_course('django'), start_time=now), [])

    def test_course_and_end_are_filled_in(self):
        start = timezone.now() + timedelta(days=1)
        lecture = CourseSession(module=self.basics, title='Loops', start_time=start)
        lecture.full_clean()
        lecture.save()
        self.assertEqual((lecture.product, lecture.end_time), (self.course, start + timedelta(hours=1)))

        task = Assignment(module=self.basics, title='Build', instructions='x')
        task.full_clean()
        self.assertEqual(task.product, self.course)
        with self.assertRaises(ValidationError) as caught:
            Assignment(product=self.course, title='Build', instructions='x').full_clean()
        self.assertIn('module', caught.exception.message_dict)


class ModulePageTests(TestCase):
    def setUp(self):
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.basics = Module.objects.create(product=self.course, title='Basics')
        self.url = self.basics.get_absolute_url()
        self.client.force_login(self.student)

    def test_tabs(self):
        lecture = add_recording(self.course, 'Loops lecture', module=self.basics)
        CourseResource.objects.create(title='Loop notes', session=lecture)
        CourseResource.objects.create(product=self.course, module=self.basics, title='Cheat sheet')
        Assignment.objects.create(product=self.course, module=self.basics, title='Build a game', instructions='x')

        page = self.client.get(self.url)
        self.assertEqual(page.context['tab'], 'lectures')
        self.assertEqual(
            page.context['tabs'],
            [('lectures', 'Lectures', 1), ('notes', 'Notes', 2), ('assignments', 'Assignments', 1),
             ('tests', 'Tests', None)],
        )
        self.assertContains(page, 'Loops lecture')
        self.assertContains(page, '1 note')
        self.assertNotContains(page, 'Cheat sheet')

        page = self.client.get(self.url, {'tab': 'notes'}).content.decode()
        self.assertLess(page.index('Loop notes'), page.index('More notes'))
        self.assertLess(page.index('More notes'), page.index('Cheat sheet'))
        self.assertNotIn('Build a game', page)

        self.assertContains(self.client.get(self.url, {'tab': 'assignments'}), 'Build a game')
        self.assertContains(self.client.get(self.url, {'tab': 'tests'}), 'Tests are coming soon')
        self.assertEqual(self.client.get(self.url, {'tab': 'wrong'}).context['tab'], 'lectures')
        self.assertContains(
            self.client.get(reverse('dashboard:dashboard')), '1\u00a0lecture \u00b7 2\u00a0notes \u00b7 1\u00a0assignment'
        )

    def test_opens_the_first_tab_with_lessons(self):
        CourseResource.objects.create(product=self.course, module=self.basics, title='Cheat sheet')
        page = self.client.get(self.url)
        self.assertEqual(page.context['tab'], 'notes')
        self.assertContains(page, 'Cheat sheet')
        self.assertContains(self.client.get(self.url, {'tab': 'lectures'}), 'no lectures yet')


class LessonFileTests(TestCase):
    """Uploaded videos and files are shown in the page. A download button is there only when the teacher allows it."""

    def setUp(self):
        use_temporary_folders(self)
        self.student = make_user()
        self.course = make_course()
        give_access(self.student, self.course)
        self.client.force_login(self.student)

    def add_file(self, name, **extra):
        return CourseResource.objects.create(
            product=self.course, title='Week 1', file_upload=SimpleUploadedFile(name, b'content'), **extra
        )

    def test_pdf_has_no_download_unless_allowed(self):
        notes = self.add_file('week1.pdf')
        page = self.client.get(notes.get_absolute_url())
        self.assertContains(page, 'data-pdf="/media/course_materials/week1.pdf"')
        self.assertContains(page, 'data-protect')
        self.assertNotContains(page, 'Download')
        self.assertNotContains(page, ' download ')

        notes.allow_download = True
        notes.save()
        page = self.client.get(notes.get_absolute_url())
        self.assertContains(page, '<a href="/media/course_materials/week1.pdf" download')
        self.assertContains(page, 'Download PDF')
        self.assertNotContains(page, 'data-protect')

    def test_uploaded_video_has_no_download_unless_allowed(self):
        lecture = add_recording(
            self.course, recording_url=None, recording_file=SimpleUploadedFile('loops.mp4', b'video bytes')
        )
        page = self.client.get(lecture.get_absolute_url())
        self.assertContains(page, '<video class="app-video" src="/media/recordings/loops.mp4"')
        self.assertContains(page, 'controlslist="nodownload"')
        self.assertNotContains(page, 'Download video')

        lecture.allow_download = True
        lecture.save()
        page = self.client.get(lecture.get_absolute_url())
        self.assertContains(page, '<a href="/media/recordings/loops.mp4" download')
        self.assertNotContains(page, 'nodownload')

    def test_video_of_a_class_that_is_not_over(self):
        lecture = add_class(self.course, hours=2, recording_file=SimpleUploadedFile('loops.mp4', b'video bytes'))
        self.assertNotContains(self.client.get(lecture.get_absolute_url()), 'loops.mp4')

    def test_local_server_can_start_in_the_middle_of_a_video(self):
        add_recording(self.course, recording_url=None, recording_file=SimpleUploadedFile('loops.mp4', b'video bytes'))
        for wanted, status, expected, content_range in (
            ('bytes=6-', 206, b'bytes', 'bytes 6-10/11'),
            ('bytes=0-', 206, b'video bytes', 'bytes 0-10/11'),
            ('bytes=99-', 200, b'video bytes', None),
            ('', 200, b'video bytes', None),
        ):
            with self.subTest(wanted=wanted):
                request = RequestFactory().get('/media/recordings/loops.mp4', headers={'Range': wanted})
                response = serve_media(request, 'recordings/loops.mp4')
                self.assertEqual((response.status_code, response.get('Content-Range')), (status, content_range))
                self.assertEqual(int(response['Content-Length']), len(expected))
                self.assertEqual(response.getvalue(), expected)

    def test_kinds_of_files(self):
        def problems(name, **fields):
            note = CourseResource(product=self.course, title='File', file_upload=name, **fields)
            try:
                note.full_clean()
            except ValidationError as error:
                return sorted(error.message_dict)
            return []

        self.assertEqual(problems('course_materials/week1.pdf'), [])
        self.assertEqual(problems('course_materials/board.JPG'), [])
        # A video belongs in a lecture. A zip cannot be read in the page, so it needs the download.
        self.assertEqual(problems('course_materials/loops.mp4'), ['file_upload'])
        self.assertEqual(problems('course_materials/code.zip'), ['allow_download'])
        self.assertEqual(problems('course_materials/code.zip', allow_download=True), [])

        labels = [
            CourseResource(file_upload=name).kind_label
            for name in ('a/week1.pdf', 'a/board.JPG', 'a/code.zip', '')
        ]
        self.assertEqual(labels, ['PDF', 'Picture', 'File', 'Notes'])

    def test_picture_and_other_files(self):
        picture = self.add_file('board.png')
        code = self.add_file('code.zip', allow_download=True)
        self.assertContains(
            self.client.get(picture.get_absolute_url()),
            '<img class="app-file-image" src="/media/course_materials/board.png"',
        )
        self.assertContains(self.client.get(code.get_absolute_url()), 'Download file')


class CourseContentAdminTests(TestCase):
    """The page where the teacher builds a course, and the forms opened from it."""

    def setUp(self):
        self.course = make_course()
        self.basics = Module.objects.create(product=self.course, title='Basics', display_order=1)
        self.advanced = Module.objects.create(product=self.course, title='Advanced', display_order=2)
        self.url = reverse('admin:course_delivery_courseoutline_change', args=[self.course.id])
        as_teacher(self)

    def test_shows_the_whole_course(self):
        waiting = add_class(self.course, 'Finished class', module=self.basics)
        add_class(self.course, 'Next class', hours=5, module=self.basics)
        old = add_recording(self.course, 'Old batch video', module=self.advanced)
        CourseResource.objects.create(title='Slides', session=old, file_upload='course_materials/slides.pdf')
        Assignment.objects.create(product=self.course, module=self.advanced, title='Build a game', instructions='x')
        CourseResource.objects.create(product=self.course, title='Lost notes')
        add_class(make_course('django'), 'Class of another course')

        page = self.client.get(self.url)
        for text in (
            '1. Basics', '2. Advanced', 'Finished class', 'Next class', 'Old batch video', 'Slides', 'Build a game',
            'Upcoming', 'Recorded', 'for Old batch video', 'view only', 'Not in a module', 'Lost notes',
        ):
            self.assertContains(page, text)
        self.assertNotContains(page, 'Class of another course')
        self.assertContains(page, '<span class="outline-todo">Needs recording</span>', count=1)
        change = reverse('admin:course_delivery_coursesession_change', args=[waiting.id])
        self.assertContains(page, f'href="{change}?outline=1#id_recording_url">Add recording</a>')
        add = reverse('admin:course_delivery_coursesession_add')
        self.assertContains(page, f'href="{add}?module={self.basics.id}&amp;outline=1"')

        page = self.client.get(reverse('admin:course_delivery_courseoutline_changelist'))
        self.assertContains(page, self.course.name)

    def test_course_without_modules(self):
        course = make_course('django')
        url = reverse('admin:course_delivery_courseoutline_change', args=[course.id])
        self.assertContains(self.client.get(url), 'no modules yet')
        add_recording(course, 'Only lecture')
        page = self.client.get(url)
        self.assertContains(page, 'Only lecture')
        add = reverse('admin:course_delivery_coursesession_add')
        self.assertContains(page, f'href="{add}?product={course.id}&amp;outline=1"')

    def test_add_a_recorded_lecture_from_the_course_page(self):
        add = f"{reverse('admin:course_delivery_coursesession_add')}?module={self.advanced.id}&outline=1"
        self.assertContains(self.client.get(add), f'<option value="{self.advanced.id}" selected>')

        # No course, no date and no join link: the module and a video are enough.
        form = {
            'module': self.advanced.id, 'title': 'Old batch video', 'description': '', 'display_order': 0,
            'meeting_platform': 'zoom', 'recording_url': 'https://youtu.be/abc123',
            'materials-TOTAL_FORMS': 0, 'materials-INITIAL_FORMS': 0,
        }
        response = self.client.post(add, form)
        self.assertRedirects(response, f'{self.url}#module-{self.advanced.id}', fetch_redirect_response=False)
        lecture = CourseSession.objects.get()
        self.assertEqual((lecture.product, lecture.module, lecture.start_time), (self.course, self.advanced, None))

        # Opened from the list of lectures, Save goes back to that list.
        change = reverse('admin:course_delivery_coursesession_change', args=[lecture.id])
        response = self.client.post(change, {**form, 'title': 'Renamed'})
        self.assertRedirects(response, reverse('admin:course_delivery_coursesession_changelist'))

        # Without a module the form explains what is missing.
        response = self.client.post(add, {**form, 'module': '', 'product': self.course.id})
        self.assertContains(response, 'Choose a module')
        self.assertEqual(CourseSession.objects.count(), 1)

    def test_add_a_module_and_a_note_from_the_course_page(self):
        add = f"{reverse('admin:course_delivery_module_add')}?product={self.course.id}&outline=1"
        response = self.client.post(
            add, {'product': self.course.id, 'title': 'Projects', 'description': '', 'display_order': 3}
        )
        module = Module.objects.get(title='Projects')
        self.assertRedirects(response, f'{self.url}#module-{module.id}', fetch_redirect_response=False)

        add = f"{reverse('admin:course_delivery_courseresource_add')}?module={module.id}&outline=1"
        response = self.client.post(
            add, {'module': module.id, 'title': 'Ideas', 'content': 'Build a game', 'display_order': 0}
        )
        self.assertRedirects(response, f'{self.url}#module-{module.id}', fetch_redirect_response=False)
        self.assertEqual(CourseResource.objects.get().product, self.course)

    def test_list_of_lectures_by_state(self):
        add_class(self.course, 'Waiting class', module=self.basics)
        add_class(self.course, 'Done class', module=self.basics, recording_url='https://youtu.be/abc')
        add_class(self.course, 'Running class', hours=0, module=self.basics)
        add_class(self.course, 'Next class', hours=5, module=self.basics, recording_url='https://youtu.be/abc')
        add_recording(self.course, 'Old video', module=self.basics)
        add_recording(self.course, 'Uploaded video', recording_url=None, recording_file='recordings/a.mp4')

        titles = ['Waiting class', 'Done class', 'Running class', 'Next class', 'Old video', 'Uploaded video']
        url = reverse('admin:course_delivery_coursesession_changelist')
        for state, expected in (
            ('needs', ['Waiting class']),
            ('recorded', ['Done class', 'Old video', 'Uploaded video']),
            ('live', ['Running class']),
            ('upcoming', ['Next class']),
        ):
            with self.subTest(state=state):
                page = self.client.get(url, {'state': state}).content.decode()
                self.assertEqual([title for title in titles if title in page], expected)

        page = self.client.get(reverse('admin:course_delivery_courseoutline_changelist'))
        self.assertEqual(page.context['cl'].result_list[0].waiting_count, 1)


class VideoMigrationTests(TransactionTestCase):
    """Migration 0006 on a database from the time when a video was a study material."""

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def test_video_material_becomes_a_lecture(self):
        newest = MigrationExecutor(connection).loader.graph.leaf_nodes()
        # Whatever happens here, the tests after this one get the newest tables again.
        self.addCleanup(self.migrate, newest)

        old = self.migrate([('course_delivery', '0005_lectures')])
        student = old.get_model('auth', 'User').objects.create(username='asha')
        course = old.get_model('products', 'MyProducts').objects.create(name='Python', slug='python', base_price=1000)
        module = old.get_model('course_delivery', 'Module').objects.create(product=course, title='Basics')
        Note = old.get_model('course_delivery', 'CourseResource')
        video = Note.objects.create(
            product=course, module=module, title='Intro video', resource_type='video',
            video_url='https://youtu.be/abc123', content='Watch this first', thumbnail='lesson_thumbnails/intro.jpg',
        )
        video.completed_by.add(student)
        video.specific_users.add(student)
        Note.objects.create(product=course, title='Uploaded video', file_upload='course_materials/loops.mp4')
        Note.objects.create(
            product=course, title='Video with slides', video_url='https://youtu.be/xyz',
            file_upload='course_materials/slides.pdf',
        )
        Note.objects.create(product=course, title='Starter code', file_upload='course_materials/code.zip')
        Note.objects.create(product=course, title='Reading', content='Chapter 1')

        new = self.migrate(newest)
        Lecture = new.get_model('course_delivery', 'CourseSession')
        Note = new.get_model('course_delivery', 'CourseResource')

        lecture = Lecture.objects.get(title='Intro video')
        self.assertEqual(
            (lecture.module_id, lecture.recording_url, lecture.description, lecture.start_time, lecture.thumbnail.name),
            (module.id, 'https://youtu.be/abc123', 'Watch this first', None, 'lesson_thumbnails/intro.jpg'),
        )
        self.assertEqual(list(lecture.completed_by.values_list('username', flat=True)), ['asha'])
        self.assertEqual(list(lecture.specific_users.values_list('username', flat=True)), ['asha'])
        self.assertEqual(Lecture.objects.get(title='Uploaded video').recording_file.name, 'course_materials/loops.mp4')

        # What was not a video is still a note. The slides now belong to their new lecture.
        with_slides = Lecture.objects.get(title='Video with slides')
        self.assertEqual(
            sorted(Note.objects.values_list('title', 'session_id', 'allow_download')),
            [('Reading', None, False), ('Starter code', None, True), ('Video with slides', with_slides.id, False)],
        )

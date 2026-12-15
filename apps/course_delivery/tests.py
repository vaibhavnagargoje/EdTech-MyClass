import shutil
import tempfile
from datetime import datetime, timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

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
        meeting_link='https://meet.example.com/room', **extra,
    )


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

    def test_materials_by_kind(self):
        self.add_notes('Reading', module=self.basics)
        self.add_notes('Watching', resource_type='video', video_url='https://youtu.be/abc')
        page = self.client.get(page_url('materials'), {'type': 'video'})
        self.assertContains(page, 'Watching')
        self.assertNotContains(page, 'Reading')
        self.assertContains(self.client.get(page_url('materials'), {'type': 'wrong'}), 'Reading')

    def test_pictures(self):
        youtube = 'https://i.ytimg.com/vi/abc123/mqdefault.jpg'
        recorded = add_class(self.course, 'Recorded', recording_url='https://youtu.be/abc123')
        planned = add_class(self.course, 'Planned', hours=5, recording_url='https://youtu.be/abc123')
        video = self.add_notes('Video', resource_type='video', video_url='https://www.youtube.com/watch?v=abc123')
        self.assertEqual([recorded.thumbnail_url, planned.thumbnail_url, video.thumbnail_url], [youtube, '', youtube])
        self.assertEqual(self.add_notes('Reading').thumbnail_url, '')
        self.assertContains(self.client.get(page_url('classes')), youtube, count=1)
        self.assertContains(self.client.get(page_url('materials')), youtube, count=1)

        planned.thumbnail = recorded.thumbnail = 'lesson_thumbnails/mine.jpg'
        planned.save()
        recorded.save()
        page = self.client.get(page_url('classes'))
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
                self.assertContains(page, f'href="{reverse("dashboard:dashboard")}" class="app-link app-back"')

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
        # Uploaded test files go to a temporary folder, not to the real media folder.
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        settings = override_settings(MEDIA_ROOT=folder)
        settings.enable()
        self.addCleanup(settings.disable)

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
        self.client.force_login(make_user('teacher@example.com', is_staff=True, is_superuser=True))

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
        self.client.force_login(make_user('teacher@example.com', is_staff=True, is_superuser=True))
        for name in ('module', 'coursesession', 'courseresource', 'assignment', 'announcement'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(f'admin:course_delivery_{name}_changelist')).status_code, 200)
                self.assertEqual(self.client.get(reverse(f'admin:course_delivery_{name}_add')).status_code, 200)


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
        self.assertContains(class_page, 'Notes and files for this class')
        self.assertContains(class_page, 'Loop notes')
        self.assertNotContains(class_page, 'Cheat sheet')

        materials = self.client.get(page_url('materials')).content.decode()
        self.assertIn('Loops class', materials)
        self.assertIn('More material', materials)
        self.assertLess(materials.index('Loop notes'), materials.index('More material'))
        self.assertLess(materials.index('More material'), materials.index('Cheat sheet'))

        self.assertContains(self.client.get(page_url('resource_detail', notes.id)), 'For the class')

    def test_class_without_notes(self):
        self.assertNotContains(self.client.get(page_url('session_detail', self.loops.id)), 'Notes and files for this class')

    def test_notes_for_one_student_stay_private(self):
        notes = CourseResource.objects.create(title='Private notes', session=self.loops)
        notes.specific_users.add(make_user('other@example.com'))
        self.assertNotContains(self.client.get(page_url('session_detail', self.loops.id)), 'Private notes')

    def test_class_of_another_course_or_module_is_refused(self):
        other_class = add_class(make_course('django'), 'Views')
        with self.assertRaises(ValidationError) as caught:
            CourseResource(product=self.course, session=other_class, title='Notes').full_clean()
        self.assertIn('session', caught.exception.message_dict)

        advanced = Module.objects.create(product=self.course, title='Advanced')
        with self.assertRaises(ValidationError) as caught:
            CourseResource(product=self.course, module=advanced, session=self.loops, title='Notes').full_clean()
        self.assertIn('module', caught.exception.message_dict)

    def test_teacher_adds_notes_on_the_class_page(self):
        self.client.force_login(make_user('teacher@example.com', is_staff=True, is_superuser=True))
        page_url_ = reverse('admin:course_delivery_coursesession_change', args=[self.loops.id])
        self.assertContains(self.client.get(page_url_), 'Notes and files for this class')
        start = timezone.localtime(self.loops.start_time)
        end = timezone.localtime(self.loops.end_time)
        prefix = 'materials'
        response = self.client.post(page_url_, {
            'product': self.course.id, 'module': self.basics.id, 'title': 'Loops class', 'description': '',
            'start_time_0': start.strftime('%Y-%m-%d'), 'start_time_1': start.strftime('%H:%M:%S'),
            'end_time_0': end.strftime('%Y-%m-%d'), 'end_time_1': end.strftime('%H:%M:%S'),
            'meeting_platform': 'zoom', 'meeting_link': 'https://meet.example.com/room', 'recording_url': '',
            f'{prefix}-TOTAL_FORMS': 1, f'{prefix}-INITIAL_FORMS': 0,
            f'{prefix}-0-title': 'Loop notes', f'{prefix}-0-resource_type': 'instruction',
            f'{prefix}-0-content': 'for i in range(3)', f'{prefix}-0-display_order': 0,
        })
        self.assertEqual(response.status_code, 302, response.content[:3000])
        notes = CourseResource.objects.get(title='Loop notes')
        self.assertEqual((notes.session, notes.product, notes.module), (self.loops, self.course, self.basics))

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.course_delivery.models import Announcement, CourseResource, CourseSession, StudentDeliverable
from Edtech.test_helpers import give_access, make_bundle, make_course, make_user


class DashboardTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course()
        self.client.force_login(self.user)
        self.url = reverse('dashboard:dashboard')

    def add_class(self, title, start, **extra):
        """Add a one hour class that starts in `start` minutes."""
        begin = timezone.now() + timedelta(minutes=start)
        return CourseSession.objects.create(
            product=self.course, title=title, start_time=begin, end_time=begin + timedelta(hours=1),
            meeting_link='https://meet.example.com/room', **extra,
        )

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f'{reverse("user:login")}?next={self.url}')

    def test_new_student_is_sent_to_the_courses(self):
        page = self.client.get(self.url)
        self.assertContains(page, 'You have no courses yet')
        self.assertContains(page, reverse('dashboard:products:products'))

    def test_enrolled_student_without_lessons(self):
        give_access(self.user, self.course)
        self.assertContains(self.client.get(self.url), 'has not added classes')

    def test_shows_classes_materials_and_files(self):
        give_access(self.user, self.course)
        self.add_class('Running class', -10)
        self.add_class('Next class', 60)
        self.add_class('Old class', -600, recording_url='https://video.example.com/1')
        self.add_class('Lost class', -600)
        CourseResource.objects.create(product=self.course, title='First notes', content='Hello')
        StudentDeliverable.objects.create(
            student=self.user, product=self.course, title='Your report', file_upload='report.pdf'
        )
        StudentDeliverable.objects.create(
            student=make_user('other@example.com'), product=self.course, title='Private report', file_upload='other.pdf'
        )

        page = self.client.get(self.url)
        for text in ('Live now', 'Running class', 'Next class', 'Your report', 'Access until'):
            self.assertContains(page, text)
        self.assertNotContains(page, 'Private report')

        classes = self.client.get(reverse('dashboard:course_delivery:classes'))
        for text in ('Running class', 'Next class', 'Old class'):
            self.assertContains(classes, text)
        self.assertNotContains(classes, 'Lost class')
        self.assertContains(self.client.get(reverse('dashboard:course_delivery:materials')), 'First notes')

    def test_next_class_is_on_top_when_nothing_is_live(self):
        give_access(self.user, self.course)
        self.add_class('Next class', 60)
        self.add_class('Later class', 600)
        page = self.client.get(self.url)
        self.assertNotContains(page, 'Live now')
        self.assertNotContains(page, 'Join class')
        self.assertContains(page, '>Upcoming</span>', count=2)
        self.assertEqual([s.title for s in page.context['first_classes']], ['Next class'])
        self.assertEqual([s.title for s in page.context['upcoming']], ['Later class'])

        self.add_class('Running class', -10)
        page = self.client.get(self.url)
        self.assertContains(page, 'is-red">Live now</span>', count=1)
        self.assertContains(page, 'Join class')
        self.assertEqual([s.title for s in page.context['first_classes']], ['Running class'])
        self.assertEqual([s.title for s in page.context['upcoming']], ['Next class', 'Later class'])

    def test_switch_between_courses(self):
        second = make_course('django')
        give_access(self.user, self.course)
        self.assertNotContains(self.client.get(self.url), 'courseSelect')

        give_access(self.user, second)
        page = self.client.get(self.url, {'course': second.id})
        self.assertContains(page, 'courseSelect')
        self.assertEqual(page.context['course'], second)
        self.assertEqual(self.client.get(self.url, {'course': 'abc'}).status_code, 200)

    def test_opens_the_course_with_the_next_class(self):
        second = make_course('django')
        give_access(self.user, self.course)
        give_access(self.user, second)
        for course in (self.course, second):
            with self.subTest(course=course.slug):
                CourseSession.objects.all().delete()
                self.add_class('Next class', 60)
                CourseSession.objects.update(product=course)
                self.assertEqual(self.client.get(self.url).context['course'], course)

    def test_chosen_course_is_remembered(self):
        second = make_course('django')
        give_access(self.user, self.course)
        give_access(self.user, second)
        for course in (self.course, second):
            with self.subTest(course=course.slug):
                self.client.get(self.url, {'course': course.id})
                for name in ('dashboard:dashboard', 'dashboard:course_delivery:classes'):
                    self.assertEqual(self.client.get(reverse(name)).context['course'], course)

        # Access to the remembered course ends: the other one is shown.
        self.user.subscriptions.filter(product=second).update(expiry_date=timezone.now())
        self.assertEqual(self.client.get(self.url).context['course'], self.course)

    def test_announcements(self):
        now = timezone.now()
        other = make_course('django')
        give_access(self.user, self.course)
        Announcement.objects.create(title='For everyone')
        Announcement.objects.create(title='For my course', product=self.course, expires_at=now + timedelta(days=1))
        Announcement.objects.create(title='For another course', product=other)
        Announcement.objects.create(title='Too old', expires_at=now - timedelta(minutes=1))
        Announcement.objects.create(title='Switched off', is_active=False)

        page = self.client.get(self.url)
        self.assertContains(page, 'For everyone')
        self.assertContains(page, 'For my course')
        for text in ('For another course', 'Too old', 'Switched off'):
            self.assertNotContains(page, text)

    def test_ended_course_is_hidden(self):
        give_access(self.user, self.course)
        self.user.subscriptions.update(expiry_date=timezone.now() - timedelta(days=1))
        self.assertContains(self.client.get(self.url), 'You have no courses yet')


class CoursesPageTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course()
        self.bundle = make_bundle(self.course)
        self.client.force_login(self.user)

    def test_list_shows_buy_or_open(self):
        url = reverse('dashboard:products:products')
        self.assertContains(self.client.get(url), 'Buy now', count=2)
        give_access(self.user, self.course)
        page = self.client.get(url)
        self.assertNotContains(page, 'Buy now')
        self.assertContains(page, 'Go to course', count=2)

    def test_empty_list(self):
        self.bundle.delete()
        self.course.delete()
        self.assertContains(self.client.get(reverse('dashboard:products:products')), 'coming soon')

    def test_detail_pages(self):
        for kind, slug in (('product', 'python'), ('bundle', 'full-plan')):
            with self.subTest(kind=kind):
                page = self.client.get(reverse('course_detail', args=[kind, slug]))
                self.assertTemplateUsed(page, 'dashboard/core_base.html')
                self.assertContains(page, reverse('checkout:checkout_view', args=[kind, slug]))
        self.assertEqual(self.client.get(reverse('course_detail', args=['other', 'python'])).status_code, 404)

    def test_visitor_can_open_details_without_signing_in(self):
        self.client.logout()
        for kind, slug in (('product', 'python'), ('bundle', 'full-plan')):
            with self.subTest(kind=kind):
                page = self.client.get(reverse('course_detail', args=[kind, slug]))
                self.assertTemplateUsed(page, 'base.html')
                self.assertContains(page, reverse('checkout:checkout_view', args=[kind, slug]))
                self.assertNotContains(page, 'Go to course')

    def test_every_course_card_opens_the_details(self):
        self.course.is_featured = self.bundle.is_featured = True
        self.course.save()
        self.bundle.save()
        for name in ('landing_page:index', 'landing_page:batches_and_explore', 'dashboard:products:products'):
            for kind, slug in (('product', 'python'), ('bundle', 'full-plan')):
                with self.subTest(page=name, kind=kind):
                    link = reverse('course_detail', args=[kind, slug])
                    self.assertContains(self.client.get(reverse(name)), f'href="{link}"')

    def test_old_detail_address_still_works(self):
        self.assertRedirects(
            self.client.get('/dashboard/products/product/python/'),
            reverse('course_detail', args=['product', 'python']),
        )

from django.contrib.auth.models import User
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from Edtech.test_helpers import PASSWORD, give_access, make_bundle, make_course, make_user

from .models import ContactSubmission

OLD_NAMES = ('counselling', 'educounsel', 'myclass', 'my class')


class PageNameTests(TestCase):
    def assert_no_old_name(self, page):
        text = page.content.decode().lower()
        for name in OLD_NAMES:
            self.assertNotIn(name, text)

    def test_public_pages(self):
        make_bundle(make_course(is_featured=True), is_featured=True)
        pages = [reverse(f'landing_page:{name}') for name in (
            'index', 'about_us', 'contact', 'careers', 'batches_and_explore', 'privacy_policy', 'terms_of_service',
        )]
        pages += [reverse('user:login'), reverse('user:register'), reverse('user:forgot_password')]
        pages += ['/robots.txt', '/llms.txt', '/site.webmanifest', '/sitemap.xml']
        for url in pages:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assert_no_old_name(page)

    def test_course_without_description(self):
        course = make_course(is_featured=True)
        course.short_description, course.description = '', None
        course.save()
        for name in ('index', 'batches_and_explore'):
            with self.subTest(page=name):
                page = self.client.get(reverse(f'landing_page:{name}'))
                self.assertContains(page, course.name)
                self.assertNotContains(page, '>None<')

    def test_pages_after_sign_in(self):
        user = make_user()
        give_access(user, make_course())
        self.client.force_login(user)
        for name in (
            'dashboard:dashboard', 'dashboard:products:products', 'user:user_profile', 'user:my_purchases',
            'user:settings', 'user:change_password', 'user:delete_account', 'checkout:payment_failed',
        ):
            with self.subTest(page=name):
                page = self.client.get(reverse(name))
                self.assertContains(page, '| Learn</title>')
                self.assert_no_old_name(page)


class PublicPagesTests(TestCase):
    def test_old_consultation_page_opens_contact(self):
        self.assertRedirects(self.client.get('/consultation/'), reverse('landing_page:contact'))

    def test_topic_cards_open_the_matching_course(self):
        course = make_course('java')
        course.name = 'Java Full Stack web Development'
        course.save()
        paths = {path['title']: path['course'] for path in self.client.get('/').context['learning_paths']}
        self.assertEqual(paths['Java Full Stack'], course)
        self.assertIsNone(paths['Python Full Stack'])
        self.assertContains(self.client.get('/'), f'href="{reverse("course_detail", args=["product", "java"])}"')

    def test_contact_form_is_saved(self):
        self.client.post(reverse('landing_page:contact'), {
            'full_name': 'Asha', 'email': 'asha@example.com', 'inquiry_type': 'GENERAL', 'message': 'Hello',
        })
        self.assertEqual(ContactSubmission.objects.get().message, 'Hello')

    def test_help_with_an_order_fills_in_the_form(self):
        user = make_user()
        order = give_access(user, make_course())
        url = f'{reverse("landing_page:contact")}?order={order.order_id}'
        self.assertNotContains(self.client.get(url), order.order_id)

        self.client.force_login(make_user('other@example.com'))
        self.assertNotContains(self.client.get(url), order.order_id)

        self.client.force_login(user)
        page = self.client.get(url)
        self.assertContains(page, f'Order ID: {order.order_id}')
        self.assertContains(page, 'value="asha@example.com"')

    def test_icons_exist(self):
        for name in ('favicon.svg', 'favicon.ico', 'apple-touch-icon.png', 'icon-192.png', 'icon-512.png'):
            self.assertIsNotNone(finders.find(name), name)

    def test_admin_opens(self):
        self.client.force_login(User.objects.create_superuser('admin', 'admin@example.com', PASSWORD))
        self.assertContains(self.client.get(reverse('admin:index')), 'Learn admin')

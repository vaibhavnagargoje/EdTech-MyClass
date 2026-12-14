import io
import re
import shutil
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.products.models import MyProducts, Order
from Edtech.test_helpers import PASSWORD, give_access, make_course, make_user

from .models import OTPVerification, PasswordResetToken, Profile

NEW_PASSWORD = 'Another-pass-77'


class SignInTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.url = reverse('user:login')

    def sign_in(self, **data):
        return self.client.post(self.url, {'email': 'asha@example.com', 'password': PASSWORD, **data})

    def test_opens_the_dashboard(self):
        self.assertRedirects(self.sign_in(), reverse('dashboard:dashboard'))

    def test_capital_letters_in_the_email_do_not_matter(self):
        self.assertRedirects(self.sign_in(email='ASHA@Example.com'), reverse('dashboard:dashboard'))

    def test_wrong_password_keeps_the_email_and_the_next_page(self):
        response = self.sign_in(password='wrong', next='/user/profile/')
        self.assertContains(response, 'not correct')
        self.assertContains(response, 'value="asha@example.com"')
        self.assertContains(response, 'value="/user/profile/"')

    def test_next_page_is_used(self):
        self.assertRedirects(self.sign_in(next=reverse('user:settings')), reverse('user:settings'))

    def test_next_page_on_another_website_is_ignored(self):
        for url in ('https://evil.example', '//evil.example', 'javascript:alert(1)'):
            with self.subTest(url=url):
                self.assertRedirects(self.sign_in(next=url), reverse('dashboard:dashboard'))
                self.client.logout()

    def test_old_pages_open_the_new_ones(self):
        self.client.force_login(self.user)
        profile = reverse('user:user_profile')
        for old in ('overview/', 'academic_info/'):
            self.assertRedirects(self.client.get(profile.replace('profile/', old)), profile)


class RegisterTests(TestCase):
    def register(self, client=None, **data):
        return (client or self.client).post(reverse('user:register'), {
            'first_name': 'Ravi', 'last_name': '', 'email': 'ravi@example.com', 'password': PASSWORD, **data,
        })

    def verify(self, code):
        return self.client.post(reverse('user:verify_otp'), {'otp': code})

    def test_register_verify_and_continue_to_checkout(self):
        make_course()
        checkout = reverse('checkout:checkout_view', args=['product', 'python'])
        self.assertRedirects(self.register(next=checkout, email='Ravi@Example.com'), reverse('user:verify_otp'))

        record = OTPVerification.objects.get()
        self.assertNotIn(PASSWORD, record.password)
        self.assertEqual(mail.outbox[0].to, ['ravi@example.com'])
        self.assertIn(record.otp, mail.outbox[0].body)

        self.assertRedirects(self.verify(record.otp), checkout)
        user = User.objects.get(email='ravi@example.com')
        self.assertTrue(user.check_password(PASSWORD))
        self.assertTrue(Profile.objects.filter(user=user).exists())
        self.assertFalse(OTPVerification.objects.exists())

    def test_verification_email(self):
        self.register(first_name='Win money')
        email = mail.outbox[0]
        code = OTPVerification.objects.get().otp
        self.assertEqual(email.subject, f'{code} is your {settings.SITE_NAME} verification code')
        html = email.alternatives[0][0]
        for text in (email.body, html):
            for part in (code, '5 minutes', settings.SITE_OWNER, reverse('landing_page:contact'), 'do not reply'):
                self.assertIn(part, text)
            # Nobody can send their own words to another person through this email.
            self.assertNotIn('Win money', text)

    def test_weak_passwords_are_refused(self):
        for password in ('password', '12345678', 'short', 'ravi@example.com'):
            with self.subTest(password=password):
                self.assertEqual(self.register(password=password).status_code, 200)
        self.assertFalse(OTPVerification.objects.exists())

    def test_same_email_cannot_register_twice(self):
        make_user('ravi@example.com')
        self.assertContains(self.register(email='RAVI@example.com'), 'already exists')

    def test_code_is_blocked_after_five_wrong_tries(self):
        self.register()
        code = OTPVerification.objects.get().otp
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(OTPVerification.MAX_ATTEMPTS):
            self.assertContains(self.verify(wrong), 'not correct')
        self.assertContains(self.verify(code), 'Too many wrong codes')
        self.assertFalse(User.objects.exists())

    def test_expired_code(self):
        self.register()
        OTPVerification.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.verify(OTPVerification.objects.get().otp), 'expired')

    def test_new_code_can_be_requested_after_one_minute(self):
        self.register()
        self.client.post(reverse('user:resend_otp'))
        self.assertEqual(len(mail.outbox), 1)

        OTPVerification.objects.update(expires_at=timezone.now() + timedelta(minutes=3), attempts=5)
        self.client.post(reverse('user:resend_otp'))
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(OTPVerification.objects.get().attempts, 0)

    def test_visitor_cannot_confirm_a_sign_up_started_by_someone_else(self):
        self.register()
        self.register(client=self.client_class(), password=NEW_PASSWORD)
        self.assertRedirects(self.verify(OTPVerification.objects.get().otp), reverse('user:register'))
        self.assertFalse(User.objects.exists())

    def test_email_problem_is_explained(self):
        with patch('Edtech.emails.send_mail', side_effect=OSError), self.assertLogs('Edtech.emails', 'ERROR'):
            self.assertContains(self.register(), 'could not send')


class PasswordTests(TestCase):
    def setUp(self):
        self.user = make_user()

    def ask_for_link(self, email='asha@example.com'):
        response = self.client.post(reverse('user:forgot_password'), {'email': email}, follow=True)
        self.assertContains(response, 'If this email has an account')

    def test_reset_by_email_link(self):
        self.ask_for_link('ASHA@example.com')
        link = re.search(r'http://testserver(\S+)', mail.outbox[0].body)[1]
        self.assertIn(f'href="http://testserver{link}"', mail.outbox[0].alternatives[0][0])
        self.assertEqual(self.client.get(link).status_code, 200)

        weak = self.client.post(link, {'new_password1': '12345678', 'new_password2': '12345678'})
        self.assertEqual(weak.status_code, 200)

        done = self.client.post(link, {'new_password1': NEW_PASSWORD, 'new_password2': NEW_PASSWORD})
        self.assertRedirects(done, reverse('user:login'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertRedirects(self.client.get(link), reverse('user:forgot_password'))

    def test_unknown_email_gets_the_same_answer(self):
        self.ask_for_link('nobody@example.com')
        self.assertEqual(mail.outbox, [])

    def test_new_link_replaces_the_old_one(self):
        self.ask_for_link()
        first = PasswordResetToken.objects.get()
        self.ask_for_link()
        first.refresh_from_db()
        self.assertFalse(first.is_valid())

    def test_change_password_keeps_the_user_signed_in(self):
        self.client.force_login(self.user)
        url = reverse('user:change_password')
        data = {'old_password': 'wrong', 'new_password1': NEW_PASSWORD, 'new_password2': NEW_PASSWORD}
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertRedirects(self.client.post(url, {**data, 'old_password': PASSWORD}), reverse('user:settings'))


class ProfileTests(TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        media = override_settings(MEDIA_ROOT=folder)
        media.enable()
        self.addCleanup(media.disable)

        self.user = make_user()
        self.client.force_login(self.user)
        self.url = reverse('user:user_profile')

    def save(self, **data):
        return self.client.post(self.url, {'first_name': 'Asha', 'last_name': 'Rao', **data})

    def profile(self):
        return Profile.objects.get(user=self.user)

    def test_save_everything(self):
        picture = io.BytesIO()
        Image.new('RGB', (10, 10), 'blue').save(picture, 'PNG')
        response = self.save(
            first_name='Aasha', phone_number='+91 9876543210', date_of_birth='2001-05-20', city='Pune',
            website='example.com', profile_picture=SimpleUploadedFile('me.png', picture.getvalue(), 'image/png'),
        )
        self.assertRedirects(response, self.url)
        profile = self.profile()
        self.assertEqual(profile.user.first_name, 'Aasha')
        self.assertEqual(profile.city, 'Pune')
        self.assertEqual(str(profile.date_of_birth), '2001-05-20')
        self.assertEqual(profile.website, 'https://example.com')
        self.assertTrue(profile.profile_picture)

        page = self.client.get(self.url)
        self.assertContains(page, 'value="2001-05-20"')
        self.assertContains(page, profile.profile_picture.url)

    def test_date_of_birth_can_be_removed(self):
        Profile.objects.filter(user=self.user).update(date_of_birth='2001-05-20')
        self.save(date_of_birth='')
        self.assertIsNone(self.profile().date_of_birth)

    def test_wrong_values_show_an_error_and_are_not_saved(self):
        wrong = {
            'date_of_birth': ['not-a-date', '2999-01-01'],
            'phone_number': ['12345678901234567890', 'call me'],
            'website': ['javascript:alert(1)', 'ftp://example.com'],
            'first_name': [''],
        }
        for field, values in wrong.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    response = self.save(**{field: value})
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(field, response.context['form'].errors)
        self.assertFalse(self.profile().website)

    def test_picture_must_be_an_image(self):
        for name in ('page.html', 'page.png'):
            with self.subTest(name=name):
                response = self.save(profile_picture=SimpleUploadedFile(name, b'<script>alert(1)</script>', 'image/png'))
                self.assertIn('profile_picture', response.context['form'].errors)
        self.assertFalse(self.profile().profile_picture)


class PurchasesPageTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course()
        self.client.force_login(self.user)
        self.url = reverse('user:my_purchases')

    def test_no_purchases(self):
        self.assertContains(self.client.get(self.url), 'No purchases yet')

    def test_paid_order_opens_the_course(self):
        give_access(self.user, self.course)
        page = self.client.get(self.url)
        self.assertContains(page, 'Active until')
        self.assertContains(page, f'?course={self.course.id}')

    def test_access_given_by_staff_is_listed(self):
        order = give_access(self.user, self.course)
        Order.objects.filter(pk=order.pk).update(status='pending')
        page = self.client.get(self.url)
        self.assertContains(page, 'Open course')
        self.assertNotContains(page, 'Complete payment')

    def test_ended_access(self):
        give_access(self.user, self.course)
        self.user.subscriptions.update(expiry_date=timezone.now() - timedelta(days=1))
        page = self.client.get(self.url)
        self.assertContains(page, 'Access ended')
        self.assertContains(page, 'Buy again')
        self.assertContains(page, reverse('checkout:checkout_view', args=['product', 'python']))

    def test_hidden_course_cannot_be_bought_again(self):
        give_access(self.user, self.course)
        self.user.subscriptions.update(expiry_date=timezone.now() - timedelta(days=1))
        MyProducts.objects.update(is_active=False)
        self.assertNotContains(self.client.get(self.url), 'Buy again')

    def test_options_of_a_paid_order(self):
        order = give_access(self.user, self.course)
        page = self.client.get(self.url)
        self.assertContains(page, reverse('checkout:invoice', args=[order.order_id]))
        self.assertContains(page, f'{reverse("landing_page:contact")}?order={order.order_id}')
        self.assertContains(page, 'pay_test')
        self.assertNotContains(page, 'Buy again')

    def test_unpaid_order_has_no_invoice(self):
        Order.objects.create(user=self.user, product=self.course, original_price=1000, final_price=1000)
        self.assertNotContains(self.client.get(self.url), 'Download invoice')

    def test_unpaid_order_can_be_completed_and_is_listed_once(self):
        for _ in range(2):
            Order.objects.create(user=self.user, product=self.course, original_price=1000, final_price=1000)
        page = self.client.get(self.url)
        self.assertContains(page, 'Complete payment', count=1)
        self.assertContains(page, reverse('checkout:checkout_view', args=['product', 'python']))


class DeleteAccountTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.order = give_access(self.user, make_course())
        Profile.objects.filter(user=self.user).update(phone_number='9876543210')
        self.client.force_login(self.user)
        self.url = reverse('user:delete_account')

    def test_needs_the_password(self):
        self.assertContains(self.client.post(self.url, {'password': 'wrong'}), 'not correct')
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_removes_personal_details_and_keeps_the_order(self):
        self.assertRedirects(self.client.post(self.url, {'password': PASSWORD}), reverse('landing_page:index'))

        self.user = User.objects.get(pk=self.user.pk)
        self.assertFalse(self.user.is_active)
        self.assertEqual((self.user.email, self.user.first_name), ('', ''))
        self.assertFalse(Profile.objects.get(user=self.user).phone_number)
        self.assertTrue(Order.objects.filter(pk=self.order.pk, status='completed').exists())
        self.assertFalse(self.user.subscriptions.filter(status='active').exists())
        self.assertFalse(self.client.login(username='asha@example.com', password=PASSWORD))

    def test_same_email_can_register_again(self):
        self.client.post(self.url, {'password': PASSWORD})
        self.client.post(reverse('user:register'), {
            'first_name': 'Asha', 'email': 'asha@example.com', 'password': NEW_PASSWORD,
        })
        self.assertTrue(OTPVerification.objects.exists())

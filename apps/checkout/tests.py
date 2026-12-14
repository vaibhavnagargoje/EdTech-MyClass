from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.checkout.emails import send_order_confirmation
from apps.checkout.invoice import InvoicePDF, make_invoice
from apps.products.models import Coupon, CouponUsage, Order, UserSubscription
from apps.user.models import Profile
from Edtech.test_helpers import give_access, make_bundle, make_coupon, make_course, make_user


@override_settings(RAZORPAY_API_KEY='key', RAZORPAY_API_SECRET_KEY='secret')
class CheckoutTestCase(TestCase):
    def setUp(self):
        patcher = patch('apps.checkout.views.razorpay.Client')
        self.razorpay = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.razorpay.order.create.return_value = {'id': 'order_1'}

        self.user = make_user()
        self.course = make_course()
        self.url = reverse('checkout:checkout_view', args=['product', 'python'])
        self.client.force_login(self.user)

    def pay(self, order_id='order_1'):
        """The browser sends this after Razorpay takes the payment."""
        return self.client.post(reverse('checkout:payment_success'), {
            'razorpay_order_id': order_id, 'razorpay_payment_id': 'pay_1', 'razorpay_signature': 'sig',
        })

    def apply(self, code):
        return self.client.post(reverse('checkout:apply_coupon'), {
            'promo_code': code, 'type': 'product', 'slug': 'python',
        }, follow=True)


class PurchaseTests(CheckoutTestCase):
    def test_visitor_signs_in_first_and_comes_back(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f'{reverse("user:login")}?next={self.url}')

    def test_buy_a_course(self):
        self.assertContains(self.client.get(self.url), 'Pay ₹1000')
        page = self.client.post(self.url)
        self.assertContains(page, 'order_1')
        self.assertEqual(page.context['razorpay_options']['amount'], 100000)

        order = Order.objects.get()
        done = self.pay()
        self.assertRedirects(done, reverse('checkout:order_complete', args=[order.order_id]))

        order.refresh_from_db()
        self.assertEqual((order.status, order.razorpay_payment_id), ('completed', 'pay_1'))
        access = UserSubscription.objects.get()
        self.assertEqual((access.user, access.product), (self.user, self.course))
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertIn(order.order_id, mail.outbox[0].body)

    def test_result_sent_twice_is_counted_once(self):
        make_coupon()
        self.apply('SAVE10')
        self.client.post(self.url)
        for _ in range(3):
            self.pay()
        self.assertEqual(UserSubscription.objects.count(), 1)
        self.assertEqual(CouponUsage.objects.count(), 1)
        self.assertEqual(Coupon.objects.get().current_uses, 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_false_signature_gives_no_access(self):
        self.client.post(self.url)
        self.razorpay.utility.verify_payment_signature.side_effect = ValueError
        with self.assertLogs('apps.checkout.views', 'WARNING'):
            self.assertRedirects(self.pay(), reverse('checkout:payment_failed'))
        self.assertEqual(Order.objects.get().status, 'failed')
        self.assertFalse(UserSubscription.objects.exists())

    def test_false_signature_does_not_change_a_paid_order(self):
        self.client.post(self.url)
        self.pay()
        self.razorpay.utility.verify_payment_signature.side_effect = ValueError
        with self.assertLogs('apps.checkout.views', 'WARNING'):
            self.pay()
        self.assertEqual(Order.objects.get().status, 'completed')

    def test_refunded_or_cancelled_order_is_not_opened_again(self):
        self.client.post(self.url)
        self.pay()
        UserSubscription.objects.all().delete()
        for status in ('refunded', 'cancelled'):
            with self.subTest(status=status):
                Order.objects.update(status=status)
                self.assertRedirects(self.pay(), reverse('user:my_purchases'))
                self.assertEqual(Order.objects.get().status, status)
                self.assertFalse(UserSubscription.objects.exists())

    def test_unknown_payment(self):
        self.assertRedirects(self.pay('order_unknown'), reverse('checkout:payment_failed'))

    def test_trying_again_uses_the_same_order(self):
        self.client.post(self.url)
        self.client.post(self.url)
        self.assertEqual(Order.objects.count(), 1)
        self.razorpay.order.create.assert_called_once()

    def test_razorpay_problem_shows_a_message(self):
        self.razorpay.order.create.side_effect = OSError('secret detail')
        with self.assertLogs('apps.checkout.views', 'ERROR'):
            page = self.client.post(self.url, follow=True)
        self.assertContains(page, 'have not been charged')
        self.assertNotContains(page, 'secret detail')
        self.assertFalse(Order.objects.exists())

    @override_settings(RAZORPAY_API_KEY=None)
    def test_missing_keys_show_a_message(self):
        with self.assertLogs('apps.checkout.views', 'ERROR'):
            self.assertContains(self.client.post(self.url, follow=True), 'have not been charged')

    def test_email_problem_does_not_stop_the_purchase(self):
        self.client.post(self.url)
        with patch('Edtech.emails.send_mail', side_effect=OSError), self.assertLogs('Edtech.emails', 'ERROR'):
            self.pay()
        self.assertEqual(Order.objects.get().status, 'completed')

    def test_owned_course_cannot_be_bought_again(self):
        give_access(self.user, self.course)
        self.assertRedirects(self.client.get(self.url), reverse('dashboard:dashboard'))
        self.client.post(self.url)
        self.assertEqual(Order.objects.count(), 1)

    def test_course_can_be_bought_again_after_it_ends(self):
        give_access(self.user, self.course)
        UserSubscription.objects.update(expiry_date=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_thank_you_page_is_private(self):
        order = give_access(self.user, self.course)
        self.client.force_login(make_user('other@example.com'))
        page = self.client.get(reverse('checkout:order_complete', args=[order.order_id]))
        self.assertEqual(page.status_code, 404)

    def test_receipt_email(self):
        make_coupon()
        self.apply('SAVE10')
        self.client.post(self.url)
        self.pay()
        order = Order.objects.get()
        link = reverse('checkout:invoice', args=[order.order_id])
        email = mail.outbox[0]
        for text in (email.body, email.alternatives[0][0]):
            for part in (link, 'Course python', order.order_id, 'pay_1', 'Access until', 'SAVE10', '-₹100.00', '₹900.00'):
                self.assertIn(part, text)
        self.assertContains(self.client.get(reverse('checkout:order_complete', args=[order.order_id])), link)

    def test_receipt_of_a_bundle_lists_its_courses(self):
        order = Order.objects.create(
            user=self.user, bundled_plan=make_bundle(self.course, make_course('java')), original_price=1500, final_price=1500,
        )
        order.mark_completed()
        self.assertTrue(send_order_confirmation(order))
        self.assertIn('Course java until', mail.outbox[0].body)

    def test_unknown_or_hidden_course_is_not_found(self):
        make_course('hidden', is_active=False)
        for args in (['other', 'python'], ['product', 'nothing'], ['product', 'hidden']):
            with self.subTest(args=args):
                self.assertEqual(self.client.get(reverse('checkout:checkout_view', args=args)).status_code, 404)


class BundleTests(CheckoutTestCase):
    def setUp(self):
        super().setUp()
        self.bundle = make_bundle(self.course, make_course('django'))
        self.url = reverse('checkout:checkout_view', args=['bundle', 'full-plan'])

    def test_bundle_opens_every_course(self):
        self.client.post(self.url)
        self.pay()
        self.assertEqual(UserSubscription.objects.filter(user=self.user).count(), 2)

    def test_bundle_can_be_bought_by_someone_who_owns_one_course(self):
        give_access(self.user, self.course)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_limit_counts_orders_and_not_courses(self):
        self.bundle.max_purchases_per_user = 2
        self.bundle.save()
        self.client.post(self.url)
        self.pay()
        UserSubscription.objects.update(expiry_date=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get(self.url).status_code, 200)


class CouponTests(CheckoutTestCase):
    def test_small_letters_work(self):
        make_coupon()
        page = self.apply(' save10 ')
        self.assertContains(page, 'Coupon applied')
        self.assertContains(page, 'Pay ₹900')

    def test_free_order_does_not_need_razorpay(self):
        make_coupon('FREE', 100)
        self.assertContains(self.apply('FREE'), 'Get free access')
        page = self.client.post(self.url, follow=True)
        self.assertContains(page, 'You are enrolled')
        self.razorpay.order.create.assert_not_called()
        self.assertEqual(UserSubscription.objects.count(), 1)

    def test_refused_coupons_explain_why(self):
        make_coupon('BIG', min_order_value=5000)
        make_coupon('OLD', valid_until=timezone.now() - timedelta(hours=1))
        make_coupon('OTHER', apply_to_all=False)
        for code, reason in (
            ('BIG', 'minimum order of ₹5000'), ('OLD', 'expired'), ('OTHER', 'does not apply'),
            ('NOPE', 'not valid'), ('', 'enter a coupon'),
        ):
            with self.subTest(code=code):
                page = self.apply(code)
                self.assertContains(page, reason)
                self.assertContains(page, 'Pay ₹1000')

    def test_coupon_can_be_removed(self):
        make_coupon()
        self.apply('SAVE10')
        page = self.client.get(reverse('checkout:remove_coupon', args=['product', 'python']), follow=True)
        self.assertContains(page, 'Pay ₹1000')

    def test_coupon_page_opened_directly(self):
        self.assertRedirects(self.client.get(reverse('checkout:apply_coupon')), reverse('dashboard:products:products'))


class InvoiceTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.course = make_course()
        self.order = give_access(self.user, self.course)
        self.client.force_login(self.user)

    def get_invoice(self, order):
        return self.client.get(reverse('checkout:invoice', args=[order.order_id]))

    def get_text(self, order):
        """Everything that is written on the invoice, as one string."""
        written = []
        write = InvoicePDF.write_text
        with patch.object(InvoicePDF, 'write_text', lambda pdf, text, **style: (written.append(text), write(pdf, text, **style))):
            make_invoice(order)
        return ' | '.join(written)

    def test_invoice_is_a_pdf_download(self):
        page = self.get_invoice(self.order)
        self.assertEqual(page['Content-Type'], 'application/pdf')
        self.assertEqual(page['Content-Disposition'], f'attachment; filename="invoice-{self.order.order_id}.pdf"')
        self.assertTrue(page.content.startswith(b'%PDF'))

    def test_invoice_is_private(self):
        self.client.force_login(make_user('other@example.com'))
        self.assertEqual(self.get_invoice(self.order).status_code, 404)
        self.client.logout()
        self.assertRedirects(
            self.get_invoice(self.order),
            f'{reverse("user:login")}?next={reverse("checkout:invoice", args=[self.order.order_id])}',
        )

    def test_only_paid_orders_have_an_invoice(self):
        for status in ('pending', 'processing', 'failed', 'cancelled'):
            Order.objects.filter(pk=self.order.pk).update(status=status)
            self.assertEqual(self.get_invoice(self.order).status_code, 404, status)

    def test_what_is_written_on_the_invoice(self):
        text = self.get_text(self.order)
        for part in (self.order.order_id, 'pay_test', 'Asha', 'asha@example.com', 'Course python', 'Total paid | ₹1,000.00'):
            self.assertIn(part, text)
        for part in ('Coupon', 'Tax', 'REFUNDED'):
            self.assertNotIn(part, text)

    def test_bundle_with_coupon(self):
        bundle = make_bundle(self.course, make_course('java'))
        order = Order.objects.create(
            user=self.user, bundled_plan=bundle, original_price=1500, discount_amount=150,
            coupon_code='SAVE10', final_price=1350,
        )
        order.mark_completed()
        text = self.get_text(order)
        for part in ('Bundle full-plan', 'Course java:', 'Coupon SAVE10 | -₹150.00', 'Total paid | ₹1,350.00'):
            self.assertIn(part, text)
        self.assertNotIn('Payment ID', text)

    def test_refunded_order_keeps_its_invoice(self):
        Order.objects.filter(pk=self.order.pk).update(status='refunded')
        self.assertEqual(self.get_invoice(self.order).status_code, 200)
        self.order.refresh_from_db()
        text = self.get_text(self.order)
        self.assertIn('REFUNDED', text)
        self.assertNotIn('Access', text)

    def test_unusual_details_do_not_break_the_invoice(self):
        User.objects.filter(pk=self.user.pk).update(first_name='आशा 😀', email='a' * 90 + '@example.com')
        Profile.objects.update_or_create(user=self.user, defaults={'address': 'x' * 500, 'city': 'Pune'})
        Order.objects.filter(pk=self.order.pk).update(razorpay_payment_id='p' * 200)
        self.assertEqual(self.get_invoice(self.order).status_code, 200)

    @override_settings(BUSINESS_ADDRESS='Baner Road, Pune')
    def test_business_address_is_printed_when_set(self):
        self.assertIn('Baner Road, Pune', self.get_text(self.order))

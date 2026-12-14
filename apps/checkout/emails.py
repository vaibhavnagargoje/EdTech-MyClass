from django.conf import settings
from django.urls import reverse

from Edtech.emails import send_site_email

from .invoice import day, money


def get_receipt_rows(order):
    """The details of an order as (label, value), without the total."""
    rows = [('Order ID', order.order_id), ('Date', day(order.payment_completed_at or order.created_at))]
    if order.razorpay_payment_id:
        rows.append(('Payment ID', order.razorpay_payment_id))
    for access in order.subscriptions.select_related('product').order_by('pk'):
        label = f'{access.product} until' if order.bundled_plan else 'Access until'
        rows.append((label, day(access.expiry_date)))
    if order.discount_amount or order.tax_amount:
        rows.append(('Price', money(order.original_price)))
    if order.discount_amount:
        label = f'Coupon {order.coupon_code}' if order.coupon_code else 'Discount'
        rows.append((label, f'-{money(order.discount_amount)}'))
    if order.tax_amount:
        rows.append(('Tax', money(order.tax_amount)))
    return rows


def send_order_confirmation(order):
    """
    Email the buyer a receipt. The payment is already done at this point, so a
    mail problem is logged and never shown as a failed purchase.
    Returns True if the email was handed to the mail server.
    """
    if not order.user.email:
        return False

    return send_site_email(
        'checkout/emails/receipt',
        f'Your purchase on {settings.SITE_NAME}: {order.item}',
        order.user.email,
        order=order,
        name=order.user.first_name or 'there',
        rows=get_receipt_rows(order),
        total=money(order.final_price),
        course_url=settings.SITE_URL + reverse('dashboard:dashboard'),
        invoice_url=settings.SITE_URL + reverse('checkout:invoice', args=[order.order_id]),
    )

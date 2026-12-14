import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse

logger = logging.getLogger(__name__)


def send_order_confirmation(order):
    """
    Email the buyer a receipt. The payment is already done at this point, so a
    mail problem is logged and never shown as a failed purchase.
    Returns True if the email was handed to the mail server.
    """
    if not order.user.email:
        return False

    body = render_to_string('checkout/email_confirmation.txt', {
        'order': order,
        'name': order.user.first_name or 'there',
        'course_url': settings.SITE_URL + reverse('dashboard:dashboard'),
        'invoice_url': settings.SITE_URL + reverse('checkout:invoice', args=[order.order_id]),
        'site_name': settings.SITE_NAME,
        'site_owner': settings.SITE_OWNER,
    })
    try:
        return bool(send_mail(
            f'Your purchase on {settings.SITE_NAME}: {order.item}',
            body,
            settings.DEFAULT_FROM_EMAIL,
            [order.user.email],
        ))
    except Exception:
        logger.exception('Could not send confirmation email for order %s', order.order_id)
        return False

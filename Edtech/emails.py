"""The emails of the website. They all use the design in templates/emails/base.html."""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse

from .context_processors import site

logger = logging.getLogger(__name__)


def send_site_email(template, subject, to, **details):
    """
    Send one email, for example template 'user/emails/otp'. It needs two files:
    .html with the design and .txt for email apps that show only text.
    A problem is logged, never raised. Returns True if the mail server took the email.
    """
    contact_url = settings.SITE_URL + reverse('landing_page:contact')
    context = {**site(None), 'contact_url': contact_url, **details}
    try:
        return bool(send_mail(
            subject,
            render_to_string(f'{template}.txt', context),
            settings.DEFAULT_FROM_EMAIL,
            [to],
            html_message=render_to_string(f'{template}.html', context),
        ))
    except Exception:
        logger.exception('Could not send the email %s', template)
        return False

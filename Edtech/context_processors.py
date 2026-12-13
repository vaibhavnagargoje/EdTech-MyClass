from django.conf import settings


def site(request):
    """Make the site name and address available in every template."""
    return {
        'SITE_NAME': settings.SITE_NAME,
        'SITE_OWNER': settings.SITE_OWNER,
        'SITE_OWNER_URL': settings.SITE_OWNER_URL,
        'SITE_URL': settings.SITE_URL,
        'SUPPORT_EMAIL': settings.SUPPORT_EMAIL,
    }

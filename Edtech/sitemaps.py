"""
Dynamic Sitemaps for Edtech
This replaces the static sitemap.xml for SEO.
"""
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from apps.products.models import BundledPlan, MyProducts


class StaticViewSitemap(Sitemap):
    """Sitemap for all static/landing pages"""
    priority = 0.8
    changefreq = 'weekly'
    protocol = 'https'

    def items(self):
        return [
            'landing_page:index',
            'landing_page:batches_and_explore',
            'landing_page:about_us',
            'landing_page:contact',
            'blog:blog_list',
            'landing_page:careers',
            'landing_page:privacy_policy',
            'landing_page:terms_of_service',
        ]

    def location(self, item):
        return reverse(item)

    def priority(self, item):
        priorities = {
            'landing_page:index': 1.0,
            'landing_page:batches_and_explore': 0.9,
            'landing_page:careers': 0.7,
            'landing_page:privacy_policy': 0.3,
            'landing_page:terms_of_service': 0.3,
        }
        return priorities.get(item, 0.5)

    def changefreq(self, item):
        if item == 'landing_page:index':
            return 'daily'
        elif item in ['landing_page:privacy_policy', 'landing_page:terms_of_service']:
            return 'yearly'
        return 'weekly'


class ToolsSitemap(Sitemap):
    """Sitemap for free tools pages - HIGH priority for tool-related searches"""
    priority = 0.9
    changefreq = 'weekly'
    protocol = 'https'

    def items(self):
        return [
            'rank_predictor:rank_predictor_home',
            'college_predictor:college_predictor_home',
        ]

    def location(self, item):
        return reverse(item)


class UserPagesSitemap(Sitemap):
    """Sitemap for user auth pages"""
    priority = 0.5
    changefreq = 'monthly'
    protocol = 'https'

    def items(self):
        return [
            'user:login',
            'user:register',
        ]

    def location(self, item):
        return reverse(item)


class CourseSitemap(Sitemap):
    """Detail pages of all active courses and bundles"""
    priority = 0.8
    changefreq = 'weekly'
    protocol = 'https'

    def items(self):
        return [*BundledPlan.objects.filter(is_active=True), *MyProducts.objects.filter(is_active=True)]

    def location(self, item):
        return reverse('course_detail', args=[item.kind, item.slug])

    def lastmod(self, item):
        return item.updated_at


# Combined sitemaps dict for urls.py
sitemaps = {
    'static': StaticViewSitemap,
    'courses': CourseSitemap,
    'tools': ToolsSitemap,
    'user': UserPagesSitemap,
}

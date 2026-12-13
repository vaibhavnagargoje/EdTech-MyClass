"""URL configuration for the Learn website."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.generic import TemplateView

from apps.products.views import product_detail

from .sitemaps import sitemaps

admin.site.site_header = f'{settings.SITE_NAME} admin'
admin.site.site_title = f'{settings.SITE_NAME} admin'

urlpatterns = [
    # Files that search engines and browsers expect at the root of the site
    path('robots.txt', TemplateView.as_view(template_name='robots.txt', content_type='text/plain'), name='robots'),
    path('llms.txt', TemplateView.as_view(template_name='llms.txt', content_type='text/plain'), name='llms'),
    path('site.webmanifest', TemplateView.as_view(template_name='site.webmanifest', content_type='application/manifest+json'), name='webmanifest'),
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps}, name='django.contrib.sitemaps.views.sitemap'),

    path('my-secure-admin-panel/', admin.site.urls),

    path('', include('apps.landing_page.urls', namespace='landing_page')),
    path('courses/<str:type>/<slug:slug>/', product_detail, name='course_detail'),
    path('rankpredictor/', include('apps.rankpredictor.urls', namespace='rank_predictor')),
    path('collegepredictor/', include('apps.collegepredictor.urls', namespace='college_predictor')),
    path('checkout/', include(('apps.checkout.urls', 'apps.checkout'), namespace='checkout')),
    path('chat/', include(('apps.chatbot.urls', 'chatbot'), namespace='chatbot')),
    path('user/', include('apps.user.urls', namespace='user')),
    path('dashboard/', include(('apps.dashboard.urls', 'apps.dashboard'), namespace='dashboard')),
    path('reviews/', include('apps.reviews.urls', namespace='reviews')),
    path('blog/', include('apps.blog.urls', namespace='blog')),
]

if settings.DEBUG:
    # In production the web server (Nginx) serves uploaded files.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += [path('__reload__/', include('django_browser_reload.urls'))]

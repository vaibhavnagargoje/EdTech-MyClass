from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = 'products'

urlpatterns = [
    path("", views.products_plans, name="products"),
    # Old address: course details are public now, at /courses/...
    path("<str:type>/<slug:slug>/", RedirectView.as_view(pattern_name='course_detail')),
]

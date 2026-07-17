from django.urls import path, include
from . import views

app_name = 'dashboard'

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path('products/', include(('apps.products.urls', 'apps.products'), namespace='products')),
    path('courses/', include(('apps.course_delivery.urls', 'apps.course_delivery'), namespace='course_delivery')),
]

	
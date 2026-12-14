from django.urls import path

from . import views
from .models import CourseResource, CourseSession

app_name = 'course_delivery'

urlpatterns = [
    # API endpoint for fetching course content
    path('api/content/', views.get_course_content_api, name='get_course_content'),
    path('api/content/<int:product_id>/', views.get_course_content_api, name='get_course_content_by_product'),

    # Pages about the selected course (?course=<id> selects another one)
    path('classes/', views.classes, name='classes'),
    path('materials/', views.materials, name='materials'),
    path('assignments/', views.assignments, name='assignments'),
    path('tests/', views.tests, name='tests'),
    path('doubts/', views.doubts, name='doubts'),
    path('schedule/', views.schedule, name='schedule'),

    # Detail pages
    path('module/<int:module_id>/', views.module_detail, name='module_detail'),
    path('module/other/', views.other_lessons, name='other_lessons'),
    path('session/<int:session_id>/', views.session_detail, name='session_detail'),
    path('resource/<int:resource_id>/', views.resource_detail, name='resource_detail'),
    path('assignment/<int:assignment_id>/', views.assignment_detail, name='assignment_detail'),

    # Progress
    path('session/<int:item_id>/done/', views.mark_done, {'model': CourseSession}, name='session_done'),
    path('resource/<int:item_id>/done/', views.mark_done, {'model': CourseResource}, name='resource_done'),
]

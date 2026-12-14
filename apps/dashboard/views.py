from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.course_delivery.access import (
    get_active_course,
    get_announcements_for_user,
    get_deliverables_for_user,
)
from apps.course_delivery.progress import CourseContent
from apps.products.utils import SubscriptionManager


@login_required
def dashboard(request):
    """
    "My Learning": the home page of one course of the student.
    Students with several courses switch between them with ?course=<id>.
    """
    user = request.user
    courses, course = get_active_course(request)
    announcements = get_announcements_for_user(user)[:3]
    if course is None:
        return render(request, 'dashboard/dashboard.html', {'courses': [], 'announcements': announcements})

    content = CourseContent(user, course)
    # Shown on top: the running classes, or the next one when nothing is live.
    first_classes = content.live or content.upcoming[:1]
    documents = get_deliverables_for_user(user, course)
    access = (
        SubscriptionManager(user).get_active_subscriptions()
        .filter(product=course).order_by('-expiry_date').first()
    )

    return render(request, 'dashboard/dashboard.html', {
        'courses': courses,
        'course': course,
        'access': access,
        'announcements': announcements,
        'content': content,
        'first_classes': first_classes,
        'upcoming': [s for s in content.upcoming if s not in first_classes][:3],
        'documents': documents,
        'is_empty': not (content.modules or documents),
    })

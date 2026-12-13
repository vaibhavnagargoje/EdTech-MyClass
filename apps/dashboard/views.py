from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from apps.course_delivery.views import (
    get_deliverables_for_user,
    get_resources_for_user,
    get_sessions_for_user,
    get_user_enrolled_products,
)
from apps.products.utils import SubscriptionManager


@login_required
def dashboard(request):
    """
    "My Learning": everything for one course of the student.
    Students with several courses switch between them with ?course=<id>.
    Without it, the course with the running or next class is shown.
    """
    user = request.user
    courses = get_user_enrolled_products(user)
    if not courses:
        return render(request, 'dashboard/dashboard.html', {'courses': []})

    now = timezone.now()
    all_sessions = get_sessions_for_user(user)  # sorted by start time
    next_class = next((session for session in all_sessions if session.end_time >= now), None)

    wanted = request.GET.get('course')
    course = next(
        (item for item in courses if str(item.id) == wanted),
        next_class.product if next_class else courses[0],
    )
    sessions = [session for session in all_sessions if session.product_id == course.id]
    live = [session for session in sessions if session.start_time <= now <= session.end_time]
    upcoming = [session for session in sessions if session.start_time > now][:5]
    recordings = [session for session in reversed(sessions) if session.end_time < now and session.recording_url][:10]
    resources = get_resources_for_user(user, course)
    documents = get_deliverables_for_user(user, course)

    access = (
        SubscriptionManager(user).get_active_subscriptions()
        .filter(product=course).order_by('-expiry_date').first()
    )

    return render(request, 'dashboard/dashboard.html', {
        'courses': courses,
        'course': course,
        'access': access,
        'live_sessions': live,
        'upcoming_sessions': upcoming,
        'recordings': recordings,
        'resources': resources,
        'documents': documents,
        'is_empty': not (live or upcoming or recordings or resources or documents),
    })

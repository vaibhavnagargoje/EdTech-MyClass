"""Who can see what: courses, classes, materials and files of a student."""
from django.db.models import Q
from django.utils import timezone

from apps.products.utils import SubscriptionManager

from .models import Announcement, CourseResource, CourseSession, StudentDeliverable

COURSE_SESSION_KEY = 'course_id'


def get_user_enrolled_products(user):
    """Get all courses the user has active access to, without repeats."""
    subscriptions = SubscriptionManager(user).get_active_subscriptions()
    courses = {sub.product_id: sub.product for sub in subscriptions if sub.product}
    return list(courses.values())


def is_enrolled(user, product_id):
    return SubscriptionManager(user).get_active_subscriptions().filter(product_id=product_id).exists()


def _visible_items(model, user, product=None):
    """
    Classes or materials of one course, or of all the user's courses.

    An item is visible when it is public, when it has no chosen students
    (everyone enrolled sees it), or when this user is one of the chosen students.
    """
    courses = get_user_enrolled_products(user)
    if product:
        courses = [course for course in courses if course == product]
    return model.objects.filter(
        Q(is_public=True) | Q(specific_users=user) | Q(specific_users__isnull=True),
        product__in=courses,
    ).distinct().select_related('product', 'module')


def get_sessions_for_user(user, product=None):
    """Classes the user can see, earliest first."""
    return _visible_items(CourseSession, user, product).order_by('start_time')


def get_resources_for_user(user, product=None):
    """Materials the user can see, in display order."""
    return (
        _visible_items(CourseResource, user, product)
        .select_related('session')
        .order_by('display_order', '-created_at')
    )


def get_deliverables_for_user(user, product=None):
    """
    Get all student-specific deliverables for a user.
    """
    queryset = StudentDeliverable.objects.filter(student=user)
    if product:
        queryset = queryset.filter(product=product)
    return queryset.select_related('product', 'session').order_by('-created_at')


def get_announcements_for_user(user):
    """Current notices for everyone and for the user's own courses, newest first."""
    return Announcement.objects.filter(
        Q(product__isnull=True) | Q(product__in=get_user_enrolled_products(user)),
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
        is_active=True,
    ).select_related('product')


def can_open(user, item):
    """Check if the user may open this class, material, assignment or module."""
    if getattr(item, 'is_public', False):
        return True
    if not is_enrolled(user, item.product_id):
        return False
    chosen = getattr(item, 'specific_users', None)
    if chosen is not None and chosen.exists():
        return chosen.filter(pk=user.pk).exists()
    return True


def remember_course(request, product_id):
    """Keep this course selected when the student opens another page."""
    if request.session.get(COURSE_SESSION_KEY) != product_id:
        request.session[COURSE_SESSION_KEY] = product_id


def get_active_course(request):
    """
    Find the course to show. Returns (all courses of the user, selected course).

    ?course=<id> selects a course and is remembered. Without a choice, the
    course with the running or next class is shown.
    """
    courses = get_user_enrolled_products(request.user)
    if not courses:
        return [], None

    by_id = {str(course.id): course for course in courses}
    wanted = by_id.get(request.GET.get('course', ''))
    if wanted:
        remember_course(request, wanted.id)
        return courses, wanted

    remembered = by_id.get(str(request.session.get(COURSE_SESSION_KEY)))
    if remembered:
        return courses, remembered

    next_class = get_sessions_for_user(request.user).filter(end_time__gte=timezone.now()).first()
    return courses, next_class.product if next_class else courses[0]

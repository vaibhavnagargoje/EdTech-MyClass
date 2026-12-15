from datetime import datetime, time, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.products.models import MyProducts

from .access import (
    can_open,
    get_active_course,
    get_deliverables_for_user,
    get_resources_for_user,
    get_sessions_for_user,
    get_user_enrolled_products,
    is_enrolled,
    remember_course,
)
from .forms import DoubtForm, SubmissionForm
from .models import Assignment, CourseResource, CourseSession, Doubt, Module, Submission
from .progress import CourseContent


@login_required
def get_course_content_api(request, product_id=None):
    """
    API endpoint to fetch course content for dashboard.
    Returns JSON with sessions, resources, and deliverables.
    """
    user = request.user
    enrolled_products = get_user_enrolled_products(user)

    # Determine active product
    if product_id:
        product = get_object_or_404(MyProducts, id=product_id)
        if product not in enrolled_products:
            return JsonResponse({'error': 'Not enrolled in this course'}, status=403)
    else:
        product = enrolled_products[0] if enrolled_products else None

    now = timezone.now()

    # Get sessions for the product
    all_sessions = get_sessions_for_user(user, product)

    # Categorize sessions
    upcoming_sessions = [s for s in all_sessions if s.start_time > now][:5]
    live_sessions = [s for s in all_sessions if s.start_time <= now <= s.end_time]
    completed_sessions = [s for s in all_sessions if s.end_time < now and s.recording_url][:10]

    # Get resources
    resources = get_resources_for_user(user, product)

    # Get deliverables
    deliverables = get_deliverables_for_user(user, product)

    def serialize_session(session):
        return {
            'id': session.id,
            'title': session.title,
            'description': session.description,
            'start_time': session.start_time.isoformat(),
            'end_time': session.end_time.isoformat(),
            'platform': session.get_meeting_platform_display(),
            'meeting_link': session.meeting_link,
            'meeting_password': session.meeting_password,
            'recording_url': session.recording_url,
            'status': session.status,
            'product_name': session.product.name,
        }

    def serialize_resource(resource):
        return {
            'id': resource.id,
            'title': resource.title,
            'resource_type': resource.resource_type,
            'resource_type_display': resource.get_resource_type_display(),
            'content': resource.content,
            'video_url': resource.video_url,
            'file_url': resource.file_upload.url if resource.file_upload else None,
            'product_name': resource.product.name,
        }

    def serialize_deliverable(deliverable):
        return {
            'id': deliverable.id,
            'title': deliverable.title,
            'file_url': deliverable.file_upload.url if deliverable.file_upload else None,
            'remarks': deliverable.remarks,
            'created_at': deliverable.created_at.isoformat(),
            'product_name': deliverable.product.name,
        }

    data = {
        'enrolled_products': [
            {'id': p.id, 'name': p.name, 'slug': p.slug}
            for p in enrolled_products
        ],
        'active_product': {
            'id': product.id,
            'name': product.name,
            'slug': product.slug
        } if product else None,
        'live_sessions': [serialize_session(s) for s in live_sessions],
        'upcoming_sessions': [serialize_session(s) for s in upcoming_sessions],
        'completed_sessions': [serialize_session(s) for s in completed_sessions],
        'resources': [serialize_resource(r) for r in resources[:20]],
        'deliverables': [serialize_deliverable(d) for d in deliverables[:10]],
    }

    return JsonResponse(data)


def access_denied(request):
    return render(request, 'course_delivery/access_denied.html', status=403)


def course_page(view):
    """
    For pages about the selected course. The view gets (request, courses, course).
    Students without a course go to the dashboard, which explains what to do.
    """
    @login_required
    @wraps(view)
    def wrapper(request):
        courses, course = get_active_course(request)
        if course is None:
            return redirect('dashboard:dashboard')
        return view(request, courses, course)
    return wrapper


# ---------- Pages about the selected course ----------

@course_page
def classes(request, courses, course):
    """Running, upcoming and recorded classes."""
    return render(request, 'course_delivery/classes.html', {
        'courses': courses,
        'course': course,
        'content': CourseContent(request.user, course),
    })


def split_by_class(items):
    """
    Material of one module as (class or None, items): one part per class in the
    order of the classes, then the material that belongs to no class.
    """
    parts = {}
    for item in items:
        parts.setdefault(item.session, []).append(item)
    loose = parts.pop(None, [])
    ordered = sorted(parts.items(), key=lambda part: (part[0].start_time, part[0].pk))
    return ordered + ([(None, loose)] if loose else [])


@course_page
def materials(request, courses, course):
    """Videos, notes and files grouped by module. ?type= shows only one kind."""
    types = {'video': 'Videos', 'instruction': 'Notes', 'document': 'Files'}
    selected = request.GET.get('type')
    if selected not in types:
        selected = ''

    groups = []
    for module in CourseContent(request.user, course).modules:
        items = [r for r in module.resources if not selected or r.resource_type == selected]
        if items:
            groups.append({'title': module.title, 'parts': split_by_class(items)})

    return render(request, 'course_delivery/materials.html', {
        'courses': courses,
        'course': course,
        'groups': groups,
        'types': [('', 'All'), *types.items()],
        'selected': selected,
    })


@course_page
def assignments(request, courses, course):
    content = CourseContent(request.user, course)
    handed_in = [a for a in content.assignments if a.submission]
    return render(request, 'course_delivery/assignments.html', {
        'courses': courses,
        'course': course,
        'has_assignments': bool(content.assignments),
        'sections': [
            ('To do', content.assignments_to_do),
            ('Waiting for marks', [a for a in handed_in if not a.submission.is_marked]),
            ('Marked', [a for a in handed_in if a.submission.is_marked]),
        ],
    })


@course_page
def tests(request, courses, course):
    """Only a placeholder until tests are built."""
    return render(request, 'course_delivery/tests.html', {'courses': courses, 'course': course})


@course_page
def doubts(request, courses, course):
    """Ask a question about the course and read the replies."""
    form = DoubtForm(
        request.POST if request.method == 'POST' else None,
        course=course,
        instance=Doubt(student=request.user, product=course),
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Your question was sent. The reply will appear on this page.')
        return redirect('dashboard:course_delivery:doubts')

    return render(request, 'course_delivery/doubts.html', {
        'courses': courses,
        'course': course,
        'form': form,
        'doubts': request.user.doubts.filter(product=course).select_related('module'),
    })


@login_required
def schedule(request):
    """One week of classes from all courses of the student. ?week= is any date in that week."""
    today = timezone.localdate()
    try:
        day = parse_date(request.GET.get('week', '')) or today
    except ValueError:  # looks like a date but does not exist, such as 2026-02-31
        day = today
    if abs((day - today).days) > 730:
        day = today

    monday = day - timedelta(days=day.weekday())
    days = [{'date': monday + timedelta(days=n), 'sessions': []} for n in range(7)]
    # Midnight to midnight in local time. Not start_time__date, which finds nothing
    # on a MySQL server without timezone tables.
    week_start = timezone.make_aware(datetime.combine(monday, time.min))
    week_end = timezone.make_aware(datetime.combine(monday + timedelta(days=7), time.min))
    for session in get_sessions_for_user(request.user).filter(
        start_time__gte=week_start, start_time__lt=week_end
    ):
        days[timezone.localdate(session.start_time).weekday()]['sessions'].append(session)

    return render(request, 'course_delivery/schedule.html', {
        'days': days,
        'today': today,
        'is_this_week': monday <= today <= days[-1]['date'],
        'has_classes': any(day['sessions'] for day in days),
        'previous_week': monday - timedelta(days=7),
        'next_week': monday + timedelta(days=7),
    })


# ---------- Pages about one module or lesson ----------

@login_required
def module_detail(request, module_id):
    module = get_object_or_404(Module.objects.select_related('product'), id=module_id)
    if not can_open(request.user, module):
        return access_denied(request)
    remember_course(request, module.product_id)
    content = CourseContent(request.user, module.product)
    group = next(group for group in content.modules if group.module == module)
    return render(request, 'course_delivery/module_detail.html', {'course': module.product, 'group': group})


@course_page
def other_lessons(request, courses, course):
    """Lessons of the selected course that are in no module."""
    group = next((g for g in CourseContent(request.user, course).modules if g.module is None), None)
    if group is None:
        return redirect('dashboard:dashboard')
    return render(request, 'course_delivery/module_detail.html', {'course': course, 'group': group})


def get_lesson_progress(request, lesson):
    """Whether the student finished this lesson, and what to open next."""
    context = {'is_done': lesson.completed_by.filter(pk=request.user.pk).exists(), 'next_lesson': None}
    # A public lesson can be opened without the course, so there is no "next" then.
    if is_enrolled(request.user, lesson.product_id):
        remember_course(request, lesson.product_id)
        context['next_lesson'] = CourseContent(request.user, lesson.product).next_after(lesson)
    return context


@login_required
def session_detail(request, session_id):
    """
    View for individual session detail page.
    """
    session = get_object_or_404(CourseSession.objects.select_related('product', 'module'), id=session_id)
    if not can_open(request.user, session):
        return access_denied(request)
    notes = list(get_resources_for_user(request.user, session.product).filter(session=session))
    read = set(request.user.completed_resources.filter(session=session).values_list('pk', flat=True))
    for item in notes:
        item.is_done = item.pk in read
    return render(request, 'course_delivery/session_detail.html', {
        'session': session,
        'product': session.product,
        'notes': notes,
        **get_lesson_progress(request, session),
    })


@login_required
def resource_detail(request, resource_id):
    """
    View for individual resource detail page.
    """
    resource = get_object_or_404(CourseResource.objects.select_related('product', 'module', 'session'), id=resource_id)
    if not can_open(request.user, resource):
        return access_denied(request)
    return render(request, 'course_delivery/resource_detail.html', {
        'resource': resource,
        'product': resource.product,
        **get_lesson_progress(request, resource),
    })


@login_required
@require_POST
def mark_done(request, model, item_id):
    """Mark a class recording or a material as done, or not done with done=0."""
    item = get_object_or_404(model, id=item_id)
    if not can_open(request.user, item):
        return access_denied(request)
    if isinstance(item, CourseSession) and not item.has_recording:
        raise Http404('Only finished classes with a recording can be marked as done')

    if request.POST.get('done') == '0':
        item.completed_by.remove(request.user)
    else:
        item.completed_by.add(request.user)
    return redirect(item)


@login_required
def assignment_detail(request, assignment_id):
    """Read the task, hand in work, and see the marks."""
    assignment = get_object_or_404(Assignment.objects.select_related('product', 'module'), id=assignment_id)
    if not can_open(request.user, assignment):
        return access_denied(request)
    remember_course(request, assignment.product_id)

    submission = Submission.objects.filter(assignment=assignment, student=request.user).first()
    is_marked = submission is not None and submission.is_marked
    if request.method == 'POST' and is_marked:
        messages.error(request, 'This assignment is already marked, so it can no longer be changed.')
        return redirect(assignment)

    form = None
    if not is_marked:
        is_post = request.method == 'POST'
        form = SubmissionForm(
            request.POST if is_post else None,
            request.FILES if is_post else None,
            instance=submission or Submission(assignment=assignment, student=request.user),
        )
        if is_post and form.is_valid():
            work = form.save(commit=False)
            work.submitted_at = timezone.now()
            # Save only the student's part, so marks given at this moment are not lost.
            work.save(update_fields=['link', 'file', 'note', 'submitted_at'] if work.pk else None)
            messages.success(request, 'Your work was handed in.')
            return redirect(assignment)
        if is_post and submission:
            # The failed form changed this object, so show what is really saved.
            submission = Submission.objects.get(pk=submission.pk)

    return render(request, 'course_delivery/assignment_detail.html', {
        'assignment': assignment,
        'product': assignment.product,
        'submission': submission,
        'form': form,
    })

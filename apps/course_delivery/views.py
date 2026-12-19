from datetime import datetime, time, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .access import (
    can_open,
    get_active_course,
    get_resources_for_user,
    get_sessions_for_user,
    is_enrolled,
    remember_course,
)
from .forms import DoubtForm, SubmissionForm
from .models import Assignment, CourseResource, CourseSession, Doubt, Module, Submission
from .progress import CourseContent, course_page_context, lecture_order


def access_denied(request):
    return render(request, 'course_delivery/access_denied.html', status=403)


def course_page(view):
    """
    For pages about the selected course. The view gets (request, page),
    where page is the context for the top of the page, with the course and its content.
    Students without a course go to the dashboard, which explains what to do.
    """
    @login_required
    @wraps(view)
    def wrapper(request):
        courses, course = get_active_course(request)
        if course is None:
            return redirect('dashboard:dashboard')
        return view(request, course_page_context(request.user, courses, course))
    return wrapper


# ---------- Pages about the selected course ----------

@course_page
def classes(request, page):
    """Running and upcoming classes. Recordings are in the modules."""
    return render(request, 'course_delivery/classes.html', page)


def split_by_class(items):
    """
    Material of one module as (class or None, items): one part per class in the
    order of the classes, then the material that belongs to no class.
    """
    parts = {}
    for item in items:
        parts.setdefault(item.session, []).append(item)
    loose = parts.pop(None, [])
    ordered = sorted(parts.items(), key=lambda part: lecture_order(part[0]))
    return ordered + ([(None, loose)] if loose else [])


@course_page
def materials(request, page):
    """All notes and files of the course, grouped by module and by lecture."""
    groups = [
        {'title': module.title, 'parts': split_by_class(module.resources)}
        for module in page['content'].modules if module.resources
    ]
    return render(request, 'course_delivery/materials.html', {**page, 'groups': groups})


@course_page
def assignments(request, page):
    content = page['content']
    handed_in = [a for a in content.assignments if a.submission]
    return render(request, 'course_delivery/assignments.html', {
        **page,
        'has_assignments': bool(content.assignments),
        'sections': [
            ('To do', content.assignments_to_do),
            ('Waiting for marks', [a for a in handed_in if not a.submission.is_marked]),
            ('Marked', [a for a in handed_in if a.submission.is_marked]),
        ],
    })


@course_page
def tests(request, page):
    """Only a placeholder until tests are built."""
    return render(request, 'course_delivery/tests.html', page)


@course_page
def doubts(request, page):
    """Ask a question about the course and read the replies."""
    course = page['course']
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
        **page,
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

def show_module(request, course, group):
    """One module with a tab for each kind of lesson. ?tab= chooses the tab."""
    tabs = [
        ('lectures', 'Lectures', len(group.sessions)),
        ('notes', 'Notes', len(group.resources)),
        ('assignments', 'Assignments', len(group.assignments)),
        # Tests are not built yet. The tab already has its place, without a number.
        ('tests', 'Tests', None),
    ]
    names = [name for name, label, count in tabs]
    tab = request.GET.get('tab')
    if tab not in names:
        # Open the first tab that has something in it.
        tab = next((name for name, label, count in tabs if count), names[0])
    return render(request, 'course_delivery/module_detail.html', {
        'course': course,
        'group': group,
        'tabs': tabs,
        'tab': tab,
        'note_parts': split_by_class(group.resources),
    })


@login_required
def module_detail(request, module_id):
    module = get_object_or_404(Module.objects.select_related('product'), id=module_id)
    if not can_open(request.user, module):
        return access_denied(request)
    remember_course(request, module.product_id)
    content = CourseContent(request.user, module.product)
    group = next(group for group in content.modules if group.module == module)
    return show_module(request, module.product, group)


@course_page
def other_lessons(request, page):
    """Lessons of the selected course that are in no module."""
    group = next((g for g in page['content'].modules if g.module is None), None)
    if group is None:
        return redirect('dashboard:dashboard')
    return show_module(request, page['course'], group)


# The tab of a module that has this kind of lesson.
LESSON_TABS = {'class': 'lectures', 'material': 'notes', 'assignment': 'assignments'}


def lesson_page_context(request, lesson):
    """What lesson_base.html needs: the module around the lesson, and what to open next."""
    context = {'lesson': lesson, 'product': lesson.product, 'group': None, 'next_lesson': None}
    # A public lesson can be opened without the course. Then its module is not shown.
    if is_enrolled(request.user, lesson.product_id):
        remember_course(request, lesson.product_id)
        content = CourseContent(request.user, lesson.product)
        group = content.group_of(lesson)
        context['group'] = group
        context['module_url'] = f'{group.get_absolute_url()}?tab={LESSON_TABS[lesson.kind]}'
        context['next_lesson'] = content.next_after(lesson)
    return context


@login_required
def session_detail(request, session_id):
    """One lecture: the link to join, or the video, with its notes."""
    session = get_object_or_404(CourseSession.objects.select_related('product', 'module'), id=session_id)
    if not can_open(request.user, session):
        return access_denied(request)
    notes = list(get_resources_for_user(request.user, session.product).filter(session=session))
    read = set(request.user.completed_resources.filter(session=session).values_list('pk', flat=True))
    for item in notes:
        item.is_done = item.pk in read
    return render(request, 'course_delivery/session_detail.html', {
        **lesson_page_context(request, session),
        'session': session,
        'notes': notes,
        'is_done': session.completed_by.filter(pk=request.user.pk).exists(),
    })


@login_required
def resource_detail(request, resource_id):
    """One note: its text and its file."""
    resource = get_object_or_404(CourseResource.objects.select_related('product', 'module', 'session'), id=resource_id)
    if not can_open(request.user, resource):
        return access_denied(request)
    return render(request, 'course_delivery/resource_detail.html', {
        **lesson_page_context(request, resource),
        'resource': resource,
        'is_done': resource.completed_by.filter(pk=request.user.pk).exists(),
    })


@login_required
@require_POST
def mark_done(request, model, item_id):
    """Mark a lecture or a note as done, or not done with done=0."""
    item = get_object_or_404(model, id=item_id)
    if not can_open(request.user, item):
        return access_denied(request)
    if isinstance(item, CourseSession) and not item.has_recording:
        raise Http404('Only a lecture with a video that can be watched can be marked as done')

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
        **lesson_page_context(request, assignment),
        'assignment': assignment,
        'submission': submission,
        'form': form,
    })

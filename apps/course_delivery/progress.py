"""Everything in one course for one student, with what is already done."""
from functools import cached_property

from django.utils import timezone

from .access import get_resources_for_user, get_sessions_for_user
from .models import Submission


def percent_done(items):
    """Whole percent of finished items, or None when there is nothing to do yet."""
    if not items:
        return None
    return sum(item.is_done for item in items) * 100 // len(items)


class ModuleGroup:
    """One module card. `module` is None for lessons that are in no module."""

    def __init__(self, module, title):
        self.module = module
        self.title = title
        self.description = module.description if module else ''
        self.sessions = []
        self.resources = []
        self.assignments = []

    @cached_property
    def lessons(self):
        """What counts for the progress, in the order a student works through it."""
        return [s for s in self.sessions if s.has_recording] + self.resources + self.assignments

    @cached_property
    def percent(self):
        return percent_done(self.lessons)

    @property
    def is_empty(self):
        return not (self.sessions or self.resources or self.assignments)


class CourseContent:
    """
    Loads a course with a fixed number of queries, however many lessons it has.

    Progress counts materials, finished classes with a recording, and
    assignments. Upcoming classes do not count, because they cannot be done yet.
    """

    def __init__(self, user, course):
        self.course = course
        self.now = timezone.now()
        self.sessions = list(get_sessions_for_user(user, course))
        self.resources = list(get_resources_for_user(user, course))
        self.assignments = list(course.assignments.select_related('module'))

        watched = set(user.completed_sessions.filter(product=course).values_list('pk', flat=True))
        read = set(user.completed_resources.filter(product=course).values_list('pk', flat=True))
        submissions = {
            submission.assignment_id: submission
            for submission in Submission.objects.filter(student=user, assignment__product=course)
        }
        for session in self.sessions:
            session.is_done = session.pk in watched
        for resource in self.resources:
            resource.is_done = resource.pk in read
        for assignment in self.assignments:
            assignment.submission = submissions.get(assignment.pk)
            assignment.is_done = assignment.submission is not None
            if assignment.submission:
                assignment.submission.assignment = assignment

    @cached_property
    def live(self):
        return [s for s in self.sessions if s.start_time <= self.now <= s.end_time]

    @cached_property
    def upcoming(self):
        return [s for s in self.sessions if s.start_time > self.now]

    @cached_property
    def recordings(self):
        """Finished classes that can be watched again, newest first."""
        return [s for s in reversed(self.sessions) if s.has_recording]

    @cached_property
    def assignments_to_do(self):
        """Earliest due date first; assignments without a date come last."""
        waiting = [a for a in self.assignments if not a.is_done]
        return sorted(waiting, key=lambda a: (a.due_date is None, a.due_date or a.created_at))

    @cached_property
    def modules(self):
        """All modules in order. Lessons without a module come last."""
        groups = {module.pk: ModuleGroup(module, module.title) for module in self.course.modules.all()}
        other = ModuleGroup(None, 'Other' if groups else 'All lessons')
        for session in self.sessions:
            groups.get(session.module_id, other).sessions.append(session)
        for resource in self.resources:
            groups.get(resource.module_id, other).resources.append(resource)
        for assignment in self.assignments:
            groups.get(assignment.module_id, other).assignments.append(assignment)
        return [*groups.values(), *([] if other.is_empty else [other])]

    @cached_property
    def lessons(self):
        return [lesson for group in self.modules for lesson in group.lessons]

    @cached_property
    def percent(self):
        return percent_done(self.lessons)

    @cached_property
    def next_lesson(self):
        """The first lesson that is not done yet."""
        return next((lesson for lesson in self.lessons if not lesson.is_done), None)

    def next_after(self, current):
        """The next unfinished lesson after this one, or the first unfinished one."""
        key = (current.kind, current.pk)
        keys = [(lesson.kind, lesson.pk) for lesson in self.lessons]
        later = self.lessons[keys.index(key) + 1:] if key in keys else []
        for lesson in [*later, *self.lessons]:
            if not lesson.is_done and (lesson.kind, lesson.pk) != key:
                return lesson
        return None

from django.contrib import admin
from django.contrib.admin.utils import unquote
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    Announcement, Assignment, CourseOutline, CourseResource, CourseSession, Doubt, Module, StudentDeliverable,
    Submission,
)
from .progress import group_by_module


def typed_text(text):
    """Show what a student typed with its line breaks and code indentation."""
    return format_html('<div style="white-space: pre-wrap;">{}</div>', text) if text else '-'


def outline_url(course_id, module_id=None):
    """The "Course content" page of a course, scrolled to one module."""
    url = reverse('admin:course_delivery_courseoutline_change', args=[course_id])
    return f'{url}#module-{module_id}' if module_id else url


def no_video(prefix=''):
    """Lectures without a video link and without a video file."""
    return (
        Q(**{f'{prefix}recording_url__isnull': True}) | Q(**{f'{prefix}recording_url': ''})
    ) & Q(**{f'{prefix}recording_file': ''})


class OutlineMixin:
    """After Save, go back to the "Course content" page when the form was opened from that page."""

    def back_to_outline(self, request, obj):
        if 'outline' not in request.GET:
            return None
        module_id = obj.pk if isinstance(obj, Module) else obj.module_id
        return HttpResponseRedirect(outline_url(obj.product_id, module_id))

    def response_post_save_add(self, request, obj):
        return self.back_to_outline(request, obj) or super().response_post_save_add(request, obj)

    def response_post_save_change(self, request, obj):
        return self.back_to_outline(request, obj) or super().response_post_save_change(request, obj)


class WaitingFilter(admin.SimpleListFilter):
    """Show only what still needs the teacher: rows where `field` is empty."""
    title = 'status'
    parameter_name = 'status'
    field = ''
    labels = ('Waiting', 'Done')

    def lookups(self, request, model_admin):
        return [('waiting', self.labels[0]), ('done', self.labels[1])]

    def queryset(self, request, queryset):
        if self.value() in ('waiting', 'done'):
            return queryset.filter(**{f'{self.field}__isnull': self.value() == 'waiting'})
        return queryset


class MarksFilter(WaitingFilter):
    field = 'marks'
    labels = ('Needs marking', 'Marked')


class AnswerFilter(WaitingFilter):
    field = 'answered_at'
    labels = ('Unanswered', 'Answered')


class StateFilter(admin.SimpleListFilter):
    """Where a lecture is in its life. "Needs recording" is the teacher's list of videos to add."""
    title = 'state'
    parameter_name = 'state'

    def lookups(self, request, model_admin):
        return [
            ('upcoming', 'Upcoming'), ('live', 'Live now'), ('needs', 'Needs recording'), ('recorded', 'Recorded'),
        ]

    def queryset(self, request, queryset):
        now = timezone.now()
        finished = Q(start_time__isnull=True) | Q(end_time__lt=now)
        choices = {
            'upcoming': Q(start_time__gt=now),
            'live': Q(start_time__lte=now, end_time__gte=now),
            'needs': finished & no_video(),
            'recorded': finished & ~no_video(),
        }
        return queryset.filter(choices[self.value()]) if self.value() in choices else queryset


@admin.register(CourseOutline)
class CourseOutlineAdmin(admin.ModelAdmin):
    """
    The place to build a course: one page with every module and, inside it, its
    lectures, notes and assignments. Courses themselves are made under Products.
    """
    list_display = ('name', 'module_count', 'lecture_count', 'waiting_count')
    search_fields = ('name',)

    def get_queryset(self, request):
        is_waiting = Q(course_sessions__end_time__lt=timezone.now()) & no_video('course_sessions__')
        return super().get_queryset(request).annotate(
            module_count=Count('modules', distinct=True),
            lecture_count=Count('course_sessions', distinct=True),
            waiting_count=Count('course_sessions', distinct=True, filter=is_waiting),
        )

    @admin.display(description='Modules', ordering='module_count')
    def module_count(self, course):
        return course.module_count

    @admin.display(description='Lectures', ordering='lecture_count')
    def lecture_count(self, course):
        return course.lecture_count

    @admin.display(description='Need a recording', ordering='waiting_count')
    def waiting_count(self, course):
        return course.waiting_count or '-'

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def change_view(self, request, object_id, form_url='', extra_context=None):
        course = self.get_object(request, unquote(object_id))
        if course is None:
            return self._get_obj_does_not_exist_redirect(request, self.opts, object_id)
        if not self.has_view_or_change_permission(request, course):
            raise PermissionDenied

        groups = group_by_module(
            course,
            course.course_sessions.all(),
            course.course_resources.select_related('session'),
            course.assignments.all(),
        )
        return TemplateResponse(request, 'admin/course_delivery/outline.html', {
            **self.admin_site.each_context(request),
            'opts': self.opts,
            'title': course.name,
            'course': course,
            'groups': groups,
            'has_modules': any(group.module for group in groups),
        })


@admin.register(Module)
class ModuleAdmin(OutlineMixin, admin.ModelAdmin):
    list_display = ('title', 'product', 'display_order', 'lessons')
    list_editable = ('display_order',)
    list_filter = ('product',)
    list_select_related = ('product',)
    search_fields = ('title', 'product__name')
    autocomplete_fields = ['product']
    ordering = ['product__name', 'display_order', 'id']

    @admin.display(description='Lessons')
    def lessons(self, module):
        return format_html('<a href="{}">Open course content</a>', outline_url(module.product_id, module.pk))


class LectureNotesInline(admin.StackedInline):
    """Notes and files added straight on the lecture. They also show under Notes in its module."""
    model = CourseResource
    fk_name = 'session'
    extra = 0
    verbose_name = 'note or file for this lecture'
    verbose_name_plural = 'Notes and files for this lecture'
    fields = ('title', 'content', 'file_upload', 'allow_download', 'display_order')
    show_change_link = True


@admin.register(CourseSession)
class LectureAdmin(OutlineMixin, admin.ModelAdmin):
    inlines = [LectureNotesInline]
    list_display = ('title', 'product', 'module', 'start_time', 'state', 'display_order')
    list_editable = ('display_order',)
    list_filter = (StateFilter, 'product', 'is_public')
    list_select_related = ('product', 'module__product')
    search_fields = ('title', 'product__name', 'description')
    autocomplete_fields = ['product', 'module', 'specific_users']

    fieldsets = (
        ('Lecture', {
            'fields': ('module', 'product', 'title', 'description', 'thumbnail', 'display_order'),
            'description': 'Choose the module. The course is filled in for you.',
        }),
        ('Live class', {
            'fields': ('start_time', 'end_time', 'meeting_platform', 'meeting_link', 'meeting_password'),
            'description': 'Leave this part empty for a recorded lecture that was never a live class here, '
                           'such as a video from an earlier batch.',
        }),
        ('Video', {
            'fields': ('recording_url', 'recording_file', 'allow_download'),
            'description': 'After a live class, add its recording here. Students see it in the same lecture.',
        }),
        ('Who can see it', {
            'classes': ('collapse',),
            'fields': ('is_public', 'specific_users'),
            'description': 'Leave "Specific users" empty to show this lecture to ALL enrolled students.',
        }),
    )

    @admin.display(description='State')
    def state(self, lecture):
        return lecture.state


@admin.register(CourseResource)
class NoteAdmin(OutlineMixin, admin.ModelAdmin):
    list_display = ('title', 'product', 'module', 'session', 'kind_label', 'allow_download', 'display_order')
    list_filter = ('product', 'allow_download', 'created_at')
    list_select_related = ('product', 'module__product', 'session')
    search_fields = ('title', 'product__name', 'content', 'session__title')
    autocomplete_fields = ['product', 'module', 'session', 'specific_users']
    list_editable = ('display_order',)

    fieldsets = (
        ('Note or file', {
            'fields': ('module', 'session', 'product', 'title', 'display_order'),
            'description': 'Choose a module. To attach the note to one lecture, choose that lecture instead: '
                           'its module is filled in for you.',
        }),
        ('Content', {
            'fields': ('content', 'file_upload', 'allow_download'),
            'description': 'A video is not a note: add it as a lecture.',
        }),
        ('Who can see it', {
            'classes': ('collapse',),
            'fields': ('is_public', 'specific_users'),
            'description': 'Leave "Specific users" empty to show this to ALL enrolled students.',
        }),
    )

    @admin.display(description='Kind')
    def kind_label(self, note):
        return note.kind_label


@admin.register(StudentDeliverable)
class StudentDeliverableAdmin(admin.ModelAdmin):
    list_display = ('title', 'student', 'product', 'created_at')
    list_filter = ('product', 'created_at')
    search_fields = ('title', 'student__username', 'student__email')
    autocomplete_fields = ['student', 'product', 'session']

    fieldsets = (
        ('Recipient', {
            'fields': ('student', 'product', 'session')
        }),
        ('File Details', {
            'fields': ('title', 'file_upload', 'remarks')
        }),
    )


@admin.register(Assignment)
class AssignmentAdmin(OutlineMixin, admin.ModelAdmin):
    list_display = ('title', 'product', 'module', 'due_date', 'max_marks')
    list_filter = ('product', 'due_date')
    list_select_related = ('product', 'module__product')
    search_fields = ('title', 'product__name')
    autocomplete_fields = ['product', 'module']
    fields = ('module', 'product', 'title', 'instructions', 'attachment', 'due_date', 'max_marks')


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    """Students hand in their work on the website. Here the teacher only marks it."""
    list_display = ('assignment', 'student', 'submitted_at', 'timing', 'marks')
    list_filter = (MarksFilter, 'assignment__product', 'submitted_at')
    list_select_related = ('assignment__product', 'student')
    search_fields = ('assignment__title', 'student__username', 'student__email')
    readonly_fields = ('assignment', 'student', 'submitted_at', 'timing', 'link', 'file', 'student_note')

    fieldsets = (
        ('Student work', {
            'fields': ('assignment', 'student', 'submitted_at', 'timing', 'link', 'file', 'student_note')
        }),
        ('Your marks', {
            'fields': ('marks', 'feedback')
        }),
    )

    @admin.display(description='Timing')
    def timing(self, submission):
        return 'Late' if submission.is_late else 'On time'

    @admin.display(description='Note')
    def student_note(self, submission):
        return typed_text(submission.note)

    def has_add_permission(self, request):
        return False


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ('title', 'product', 'is_active', 'expires_at', 'created_at')
    list_filter = ('is_active', 'product')
    search_fields = ('title', 'message')
    autocomplete_fields = ['product']


@admin.register(Doubt)
class DoubtAdmin(admin.ModelAdmin):
    """Students ask on the website. Here the teacher only replies."""
    list_display = ('question_start', 'student', 'product', 'created_at', 'answered_at')
    list_filter = (AnswerFilter, 'product', 'created_at')
    list_select_related = ('student', 'product')
    search_fields = ('question', 'student__username', 'student__email')
    readonly_fields = ('student', 'product', 'module', 'full_question', 'created_at', 'answered_at')
    fields = ('student', 'product', 'module', 'created_at', 'full_question', 'answer', 'answered_at')

    @admin.display(description='Question')
    def question_start(self, doubt):
        return doubt.question[:80]

    @admin.display(description='Question')
    def full_question(self, doubt):
        return typed_text(doubt.question)

    def has_add_permission(self, request):
        return False

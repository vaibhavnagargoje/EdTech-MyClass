from django.contrib import admin
from django.utils.html import format_html

from .models import (
    Announcement, Assignment, CourseResource, CourseSession, Doubt, Module, StudentDeliverable, Submission,
)


def typed_text(text):
    """Show what a student typed with its line breaks and code indentation."""
    return format_html('<div style="white-space: pre-wrap;">{}</div>', text) if text else '-'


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


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ('title', 'product', 'display_order')
    list_editable = ('display_order',)
    list_filter = ('product',)
    list_select_related = ('product',)
    search_fields = ('title', 'product__name')
    autocomplete_fields = ['product']
    ordering = ['product__name', 'display_order', 'id']


class ClassMaterialInline(admin.StackedInline):
    """Notes and files added straight on the class. They also show in Study Material."""
    model = CourseResource
    fk_name = 'session'
    extra = 0
    verbose_name = 'note or file for this class'
    verbose_name_plural = 'Notes and files for this class'
    fields = ('title', 'resource_type', 'content', 'video_url', 'file_upload', 'display_order')
    show_change_link = True


@admin.register(CourseSession)
class CourseSessionAdmin(admin.ModelAdmin):
    inlines = [ClassMaterialInline]
    list_display = ('title', 'product', 'module', 'start_time', 'meeting_platform', 'status', 'is_public')
    list_filter = ('meeting_platform', 'start_time', 'is_public', 'product')
    list_select_related = ('product', 'module__product')
    search_fields = ('title', 'product__name', 'description')
    autocomplete_fields = ['product', 'module', 'specific_users']

    fieldsets = (
        ('Course Info', {
            'fields': ('product', 'module', 'title', 'description', 'thumbnail')
        }),
        ('Schedule', {
            'fields': ('start_time', 'end_time')
        }),
        ('Meeting Details', {
            'fields': ('meeting_platform', 'meeting_link', 'meeting_password', 'recording_url')
        }),
        ('Access Control', {
            'fields': ('is_public', 'specific_users'),
            'description': 'Leave "Specific users" empty to make this session available to ALL enrolled students.'
        }),
    )


@admin.register(CourseResource)
class CourseResourceAdmin(admin.ModelAdmin):
    list_display = ('title', 'product', 'module', 'session', 'resource_type', 'display_order', 'created_at')
    list_filter = ('resource_type', 'product', 'created_at')
    list_select_related = ('product', 'module__product', 'session')
    search_fields = ('title', 'product__name', 'content', 'session__title')
    autocomplete_fields = ['product', 'module', 'session', 'specific_users']
    list_editable = ('display_order',)

    fieldsets = (
        ('Resource Info', {
            'fields': ('product', 'module', 'session', 'title', 'resource_type', 'display_order'),
            'description': 'Pick a class to show these notes on that class. Its module is filled in for you.',
        }),
        ('Content', {
            'fields': ('content', 'video_url', 'file_upload', 'thumbnail')
        }),
        ('Access Control', {
            'fields': ('is_public', 'specific_users'),
            'description': 'Leave "Specific users" empty to make this resource available to ALL enrolled students.'
        }),
    )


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
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ('title', 'product', 'module', 'due_date', 'max_marks')
    list_filter = ('product', 'due_date')
    list_select_related = ('product', 'module__product')
    search_fields = ('title', 'product__name')
    autocomplete_fields = ['product', 'module']
    fields = ('product', 'module', 'title', 'instructions', 'attachment', 'due_date', 'max_marks')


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

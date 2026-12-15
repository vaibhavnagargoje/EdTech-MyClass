import uuid
from urllib.parse import parse_qs, quote, urlparse

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.products.models import MyProducts


def split_link(link):
    """Returns (host without www or m, list of path pieces, query text)."""
    parts = urlparse(link)
    host = (parts.hostname or '').removeprefix('www.').removeprefix('m.')
    return host, [piece for piece in parts.path.split('/') if piece], parts.query


def get_youtube_id(link):
    """The video id of any kind of YouTube link, safe to use in an address, or ''."""
    if not link:
        return ''
    host, path, query = split_link(link)
    video_id = ''
    if host == 'youtu.be' and path:
        video_id = path[0]
    elif host in ('youtube.com', 'youtube-nocookie.com'):
        if path and path[0] in ('embed', 'shorts', 'live') and len(path) > 1:
            video_id = path[1]
        else:
            video_id = parse_qs(query).get('v', [''])[0]
    return quote(video_id, safe='')


def get_embed_url(link):
    """
    Turn a normal YouTube or Vimeo link into one that can play inside a page.
    Returns '' when the link is not a video we can embed.
    """
    if not link:
        return ''
    video_id = get_youtube_id(link)
    if video_id:
        return f'https://www.youtube-nocookie.com/embed/{video_id}'

    host, path, _ = split_link(link)
    if host == 'player.vimeo.com':
        return link
    if host == 'vimeo.com' and path and path[-1].isdigit():
        return f'https://player.vimeo.com/video/{path[-1]}'
    return ''


def submission_path(instance, filename):
    """Keep each student file in its own folder with a name nobody can guess."""
    return f'submissions/{uuid.uuid4().hex}/{filename}'


class Module(models.Model):
    """
    One part of a course, for example "Python Basics" or "Advanced Python".
    Classes, materials and assignments are grouped by module on the dashboard.
    """
    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE, related_name='modules', verbose_name='course')
    title = models.CharField(max_length=200, help_text="E.g., 'Core Python'")
    description = models.CharField(max_length=300, blank=True)
    display_order = models.IntegerField(default=0, help_text="Smaller numbers come first.")

    class Meta:
        ordering = ['display_order', 'id']
        constraints = [
            models.UniqueConstraint(fields=['product', 'title'], name='unique_module_title_in_course'),
        ]

    def __str__(self):
        return f"{self.product.name} / {self.title}"

    def get_absolute_url(self):
        return reverse('dashboard:course_delivery:module_detail', args=[self.pk])


class ModuleItem(models.Model):
    """Shared by everything that can be placed inside a module."""
    module = models.ForeignKey(
        Module, on_delete=models.SET_NULL, null=True, blank=True, related_name='%(class)ss',
        help_text="Optional. Must belong to the same course.",
    )

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if self.module_id and self.product_id and self.module.product_id != self.product_id:
            raise ValidationError({'module': 'This module belongs to a different course.'})


class Lesson(ModuleItem):
    """Shared by classes and materials, which can have a picture."""
    thumbnail = models.ImageField(
        upload_to='lesson_thumbnails/', blank=True,
        help_text="Optional. A wide picture, best 1280 x 720. YouTube videos get their own picture automatically.",
    )

    class Meta:
        abstract = True

    # The link of the video to show, set by each kind of lesson.
    video_link = ''

    @property
    def embed_url(self):
        return get_embed_url(self.video_link)

    @property
    def thumbnail_url(self):
        """The uploaded picture, else the one from YouTube, else ''."""
        if self.thumbnail:
            return self.thumbnail.url
        video_id = get_youtube_id(self.video_link)
        return f'https://i.ytimg.com/vi/{video_id}/mqdefault.jpg' if video_id else ''


class CourseSession(Lesson):
    """
    Represents a LIVE class/session (Zoom, Meet, etc.)
    """
    PLATFORM_CHOICES = [
        ('zoom', 'Zoom'),
        ('meet', 'Google Meet'),
        ('teams', 'Microsoft Teams'),
        ('other', 'Other'),
    ]

    # Link to the product (Course)
    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE, related_name='course_sessions')

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)

    # Scheduling
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()

    # Session Details
    meeting_platform = models.CharField(max_length=20, choices=PLATFORM_CHOICES, default='zoom')
    meeting_link = models.URLField(help_text="The join link for the student")
    meeting_password = models.CharField(max_length=50, blank=True, help_text="Optional meeting password")

    # Post-session
    recording_url = models.URLField(blank=True, null=True, help_text="Link to watch the replay")

    # --- ACCESS CONTROL LOGIC ---
    is_public = models.BooleanField(default=False, help_text="If checked, ANYONE can see this (even non-enrolled).")

    # If this is empty, we assume ALL enrolled students can see it.
    # If users are selected here, ONLY these specific users can see it.
    specific_users = models.ManyToManyField(
        User,
        blank=True,
        related_name='special_sessions',
        help_text="Select users ONLY for 1-on-1 or special group sessions. Leave empty for all enrolled students."
    )

    # Students who watched the recording
    completed_by = models.ManyToManyField(User, blank=True, related_name='completed_sessions')

    created_at = models.DateTimeField(auto_now_add=True)

    kind = 'class'

    class Meta:
        ordering = ['start_time']
        verbose_name = "Live Session"

    def __str__(self):
        return f"{self.title} - {self.start_time.strftime('%d %b %H:%M')}"

    def get_absolute_url(self):
        return reverse('dashboard:course_delivery:session_detail', args=[self.pk])

    @property
    def status(self):
        now = timezone.now()
        if now < self.start_time:
            return "Upcoming"
        elif self.start_time <= now <= self.end_time:
            return "Live"
        else:
            return "Completed"

    @property
    def has_recording(self):
        """Only a finished class with a recording counts as a lesson to complete."""
        return bool(self.recording_url) and self.end_time < timezone.now()

    @property
    def video_link(self):
        return self.recording_url if self.has_recording else ''


class CourseResource(Lesson):
    """
    Represents Static Content (Instructions, Videos, PDFs)
    """
    TYPE_CHOICES = [
        ('video', 'Video'),
        ('instruction', 'Text Instruction/Note'),
        ('document', 'PDF/File'),
    ]

    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE, related_name='course_resources')
    title = models.CharField(max_length=200)
    resource_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='instruction')
    session = models.ForeignKey(
        CourseSession, on_delete=models.SET_NULL, null=True, blank=True, related_name='materials',
        verbose_name='class',
        help_text="Optional. The class these notes are for. They show on that class and in Study Material.",
    )

    # Content
    content = models.TextField(blank=True, help_text="Main text content or description")
    video_url = models.URLField(blank=True, null=True, help_text="YouTube/Vimeo/S3 link")
    file_upload = models.FileField(upload_to='course_materials/', blank=True, null=True)

    # --- ACCESS CONTROL LOGIC ---
    is_public = models.BooleanField(default=False)

    # Same logic: Empty = All Enrolled, Populated = Restricted
    specific_users = models.ManyToManyField(
        User,
        blank=True,
        related_name='special_resources',
        help_text="Limit visibility to specific users only."
    )

    # Students who marked this as done
    completed_by = models.ManyToManyField(User, blank=True, related_name='completed_resources')

    display_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    kind = 'material'

    class Meta:
        ordering = ['display_order', '-created_at']

    def __str__(self):
        return f"{self.title} ({self.get_resource_type_display()})"

    def take_course_from_class(self):
        """Notes added on the class page in admin take the course and module of their class."""
        if self.session_id:
            if not self.product_id:
                self.product_id = self.session.product_id
            if not self.module_id:
                self.module_id = self.session.module_id

    def save(self, *args, **kwargs):
        self.take_course_from_class()
        super().save(*args, **kwargs)

    def clean(self):
        self.take_course_from_class()
        super().clean()
        if self.session_id and self.session.product_id != self.product_id:
            raise ValidationError({'session': 'This class belongs to a different course.'})
        if self.session_id and self.session.module_id and self.module_id != self.session.module_id:
            raise ValidationError({'module': f'Its class is in the module "{self.session.module.title}".'})

    def get_absolute_url(self):
        return reverse('dashboard:course_delivery:resource_detail', args=[self.pk])

    @property
    def kind_label(self):
        return {'video': 'Video', 'document': 'File'}.get(self.resource_type, 'Notes')

    @property
    def icon(self):
        return {'video': 'fa-play', 'document': 'fa-file-lines'}.get(self.resource_type, 'fa-note-sticky')

    @property
    def video_link(self):
        return self.video_url


class StudentDeliverable(models.Model):
    """
    Represents a file specifically uploaded for ONE student.
    E.g., A personalized report card, a counselling summary, or a specific homework file.
    """
    # Link to the specific student (Required)
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='my_deliverables')

    # Link to the course (Required - so we know which dashboard to show it on)
    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE, related_name='student_deliverables')

    # Optional: Link to a specific session (if this file is a result of that session)
    session = models.ForeignKey(CourseSession, on_delete=models.SET_NULL, null=True, blank=True, related_name='deliverables')

    title = models.CharField(max_length=200, help_text="E.g., 'Your Counselling Report - 20th Dec'")
    file_upload = models.FileField(upload_to='student_specific_files/%Y/%m/')
    remarks = models.TextField(blank=True, help_text="Private note for the student regarding this file")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Student Specific File"
        verbose_name_plural = "Student Specific Files"
        ordering = ['-created_at']

    def __str__(self):
        return f"File for {self.student.username}: {self.title}"


class Assignment(ModuleItem):
    """A task for every student of a course. Students hand in a link or a file."""
    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE, related_name='assignments', verbose_name='course')
    title = models.CharField(max_length=200)
    instructions = models.TextField(help_text="What the student has to do")
    attachment = models.FileField(upload_to='assignments/', blank=True, help_text="Optional file, such as starter code")
    due_date = models.DateTimeField(null=True, blank=True, help_text="Optional. Late work is accepted and marked as late.")
    max_marks = models.PositiveSmallIntegerField(default=100)
    created_at = models.DateTimeField(auto_now_add=True)

    kind = 'assignment'
    icon = 'fa-laptop-code'

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.title} ({self.product.name})"

    def get_absolute_url(self):
        return reverse('dashboard:course_delivery:assignment_detail', args=[self.pk])

    @property
    def is_overdue(self):
        return self.due_date is not None and self.due_date < timezone.now()


class Submission(models.Model):
    """The work one student handed in for an assignment, with the teacher's marks."""
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='submissions')

    link = models.URLField(blank=True)
    file = models.FileField(upload_to=submission_path, max_length=255, blank=True)
    note = models.TextField(blank=True, max_length=2000)
    submitted_at = models.DateTimeField(default=timezone.now)

    marks = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Once marks are saved the student can no longer change the work."
    )
    feedback = models.TextField(blank=True)

    class Meta:
        ordering = ['-submitted_at']
        constraints = [
            models.UniqueConstraint(fields=['assignment', 'student'], name='one_submission_per_student'),
        ]

    def __str__(self):
        return f"{self.assignment.title} by {self.student.username}"

    def clean(self):
        super().clean()
        if self.marks is not None and self.marks > self.assignment.max_marks:
            raise ValidationError({'marks': f'The highest mark for this assignment is {self.assignment.max_marks}.'})

    @property
    def is_marked(self):
        return self.marks is not None

    @property
    def is_late(self):
        due = self.assignment.due_date
        return due is not None and self.submitted_at > due


class Announcement(models.Model):
    """A short notice at the top of the dashboard."""
    product = models.ForeignKey(
        MyProducts, on_delete=models.CASCADE, null=True, blank=True, related_name='announcements',
        verbose_name='course', help_text="Leave empty to show it to everyone.",
    )
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Optional. Hidden after this time.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class Doubt(ModuleItem):
    """A question from one student and the teacher's reply. Other students never see it."""
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='doubts')
    product = models.ForeignKey(MyProducts, on_delete=models.CASCADE, related_name='doubts', verbose_name='course')
    question = models.TextField(max_length=2000)
    answer = models.TextField(blank=True)
    answered_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.student.username}: {self.question[:60]}"

    def save(self, *args, **kwargs):
        if not self.answer.strip():
            self.answered_at = None
        elif self.answered_at is None:
            self.answered_at = timezone.now()
        super().save(*args, **kwargs)

import uuid
from datetime import timedelta
from urllib.parse import parse_qs, quote, urlparse

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from apps.products.models import MyProducts

from .files import VIDEO_TYPES, file_kind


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
        help_text="The part of the course this belongs to.",
    )

    class Meta:
        abstract = True

    def take_course_from_module(self):
        """Choosing the module is enough: the course is the one of that module."""
        if self.module_id and not self.product_id:
            self.product_id = self.module.product_id

    def must_have_module(self):
        """In a course with modules every lesson is in a module, so none ends up in "Other"."""
        return True

    def clean(self):
        super().clean()
        self.take_course_from_module()
        if not self.product_id:
            raise ValidationError('Choose a module or a course.')
        if self.module_id and self.module.product_id != self.product_id:
            raise ValidationError({'module': 'This module belongs to a different course.'})
        if not self.module_id and self.must_have_module() and self.product.modules.exists():
            raise ValidationError({'module': 'Choose a module. This course is organised in modules.'})

    def save(self, *args, **kwargs):
        self.take_course_from_module()
        super().save(*args, **kwargs)


class CourseSession(ModuleItem):
    """
    One lecture of a course.

    A live class has a date and a join link, and gets its video after the class.
    A recorded lecture, such as one from an earlier batch, has no date: only a video.
    """
    PLATFORM_CHOICES = [
        ('zoom', 'Zoom'),
        ('meet', 'Google Meet'),
        ('teams', 'Microsoft Teams'),
        ('other', 'Other'),
    ]

    product = models.ForeignKey(
        MyProducts, on_delete=models.CASCADE, related_name='course_sessions', blank=True,
        verbose_name='course', help_text="Filled in from the module.",
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    thumbnail = models.ImageField(
        upload_to='lesson_thumbnails/', blank=True, verbose_name='picture',
        help_text="Optional. A wide picture, best 1280 x 720. YouTube videos get their own picture automatically.",
    )
    display_order = models.IntegerField(
        default=0, help_text="Smaller numbers come first. Lectures with the same number are sorted by date.",
    )

    # The live class. All empty for a lecture that was never a live class on this website.
    start_time = models.DateTimeField(null=True, blank=True)
    end_time = models.DateTimeField(null=True, blank=True, help_text="Empty means one hour after the start.")
    meeting_platform = models.CharField(max_length=20, choices=PLATFORM_CHOICES, default='zoom')
    meeting_link = models.URLField(blank=True, help_text="The link students join with. It can be added later.")
    meeting_password = models.CharField(max_length=50, blank=True, help_text="Optional meeting password")

    # The video: the recording of the live class, or the whole lecture when there was no live class.
    recording_url = models.URLField(
        blank=True, null=True, verbose_name='video link',
        help_text="A YouTube or Vimeo link. Set the video to Unlisted.",
    )
    recording_file = models.FileField(
        upload_to='recordings/', blank=True, max_length=255,
        validators=[FileExtensionValidator(VIDEO_TYPES)], verbose_name='video file',
        help_text="Or upload the video as an MP4 file. Use a link or a file, not both.",
    )
    allow_download = models.BooleanField(
        default=False,
        help_text="Students may download the uploaded video file. Without this they can only watch it on the website.",
    )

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

    # Students who watched the video
    completed_by = models.ManyToManyField(User, blank=True, related_name='completed_sessions')

    created_at = models.DateTimeField(auto_now_add=True)

    kind = 'class'

    class Meta:
        ordering = ['start_time']
        verbose_name = 'lecture'

    def __str__(self):
        if self.start_time is None:
            return self.title
        return f"{self.title} - {timezone.localtime(self.start_time).strftime('%d %b %H:%M')}"

    def get_absolute_url(self):
        return reverse('dashboard:course_delivery:session_detail', args=[self.pk])

    def fix_times(self):
        """A class without an end takes one hour. A recorded lecture has no times at all."""
        if self.start_time is None:
            self.end_time = None
        elif self.end_time is None:
            self.end_time = self.start_time + timedelta(hours=1)

    def clean(self):
        super().clean()
        if self.end_time and not self.start_time:
            raise ValidationError({'start_time': 'Add when the class starts, or clear the end.'})
        self.fix_times()
        if self.start_time and self.end_time <= self.start_time:
            raise ValidationError({'end_time': 'The class must end after it starts.'})
        if self.recording_url and self.recording_file:
            raise ValidationError({'recording_file': 'Use a video link or a video file, not both.'})
        if not self.start_time and not self.has_video:
            raise ValidationError('Add the date of the live class, or the video of a recorded lecture.')

    def save(self, *args, **kwargs):
        self.fix_times()
        super().save(*args, **kwargs)
        # The notes of a lecture stay in its course and module.
        self.materials.update(product_id=self.product_id, module_id=self.module_id)

    @property
    def status(self):
        """For students: "Upcoming", "Live" or "Completed". A recorded lecture is always completed."""
        now = timezone.now()
        if self.start_time is None or self.end_time < now:
            return "Completed"
        return "Upcoming" if now < self.start_time else "Live"

    @property
    def state(self):
        """For the teacher: the same, but a finished lecture is "Recorded" or "Needs recording"."""
        status = self.status
        if status != "Completed":
            return status
        return "Recorded" if self.has_video else "Needs recording"

    @property
    def day_label(self):
        """A few words for a list: the day of the class, or that it never was one."""
        if self.start_time is None:
            return 'Recorded lecture'
        day = date_format(timezone.localtime(self.start_time), 'j M')
        return {'Upcoming': f'Upcoming \u00b7 {day}', 'Live': 'Live now'}.get(self.status, day)

    @property
    def has_video(self):
        return bool(self.recording_url or self.recording_file)

    @property
    def has_recording(self):
        """A video that can be watched now. Before a live class ends it does not count."""
        return self.has_video and self.status == "Completed"

    @property
    def video_link(self):
        return self.recording_url if self.has_recording else ''

    @property
    def embed_url(self):
        """The address of the YouTube or Vimeo player, or ''."""
        return get_embed_url(self.video_link)

    @property
    def video_src(self):
        """What our own player plays: the uploaded file, or a link that ends in .mp4. Else ''."""
        if not self.has_recording:
            return ''
        if self.recording_file:
            return self.recording_file.url
        link = self.recording_url or ''
        return link if file_kind(urlparse(link).path) == 'video' else ''

    @property
    def thumbnail_url(self):
        """The uploaded picture, else the one from YouTube, else ''."""
        if self.thumbnail:
            return self.thumbnail.url
        video_id = get_youtube_id(self.video_link)
        return f'https://i.ytimg.com/vi/{video_id}/mqdefault.jpg' if video_id else ''


class CourseResource(ModuleItem):
    """
    Something to read: typed notes, a PDF, a picture or any other file.
    Videos are lectures, not notes.
    """
    product = models.ForeignKey(
        MyProducts, on_delete=models.CASCADE, related_name='course_resources', blank=True,
        verbose_name='course', help_text="Filled in from the module or the lecture.",
    )
    title = models.CharField(max_length=200)
    session = models.ForeignKey(
        CourseSession, on_delete=models.SET_NULL, null=True, blank=True, related_name='materials',
        verbose_name='lecture',
        help_text="Optional. The note then shows on that lecture and always stays in the module of that lecture.",
    )

    # Content
    content = models.TextField(blank=True, verbose_name='text', help_text="Typed notes, or a few words about the file.")
    file_upload = models.FileField(
        upload_to='course_materials/', blank=True, null=True, verbose_name='file',
        help_text="A PDF or a picture opens on the website. Other files, such as a zip, can only be downloaded.",
    )
    allow_download = models.BooleanField(
        default=False, help_text="Students may download the file. Without this they can only read it on the website.",
    )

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
        verbose_name = 'note or file'
        verbose_name_plural = 'notes and files'

    def __str__(self):
        return f"{self.title} ({self.kind_label})"

    def follow_lecture(self):
        """A note of a lecture is always in the course and module of that lecture."""
        lecture = self.session
        if lecture is not None:
            self.product_id = lecture.product_id
            self.module_id = lecture.module_id

    def must_have_module(self):
        # The module of a note on a lecture is decided by that lecture.
        return self.session is None

    def save(self, *args, **kwargs):
        self.follow_lecture()
        super().save(*args, **kwargs)

    def clean(self):
        self.follow_lecture()
        super().clean()
        kind = self.file_kind
        if kind == 'video':
            raise ValidationError({'file_upload': 'Add a video as a lecture, so it plays in the video player.'})
        if kind == 'other' and not self.allow_download:
            raise ValidationError({
                'allow_download': 'This kind of file cannot be read on the website. Tick this box so students can get it.',
            })

    def get_absolute_url(self):
        return reverse('dashboard:course_delivery:resource_detail', args=[self.pk])

    @property
    def file_kind(self):
        """'pdf', 'image', 'video' or 'other', and '' for typed notes without a file."""
        return file_kind(self.file_upload.name) if self.file_upload else ''

    @property
    def kind_label(self):
        return {'pdf': 'PDF', 'image': 'Picture', '': 'Notes'}.get(self.file_kind, 'File')

    @property
    def icon(self):
        return {'pdf': 'fa-file-pdf', 'image': 'fa-image', '': 'fa-note-sticky'}.get(self.file_kind, 'fa-file-lines')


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
    product = models.ForeignKey(
        MyProducts, on_delete=models.CASCADE, related_name='assignments', blank=True,
        verbose_name='course', help_text="Filled in from the module.",
    )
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
    def due_label(self):
        if self.due_date is None:
            return 'No due date'
        return f"Due {date_format(timezone.localtime(self.due_date), 'j M')}"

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

    def must_have_module(self):
        # A question may be about the whole course.
        return False

    def save(self, *args, **kwargs):
        if not self.answer.strip():
            self.answered_at = None
        elif self.answered_at is None:
            self.answered_at = timezone.now()
        super().save(*args, **kwargs)


class CourseOutline(MyProducts):
    """
    A course as the teacher builds it. No table of its own: it only gives admin
    the "Course content" page, with every module and lesson of one course.
    """

    class Meta:
        proxy = True
        verbose_name = 'course content'
        verbose_name_plural = 'course content'

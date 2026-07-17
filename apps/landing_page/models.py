from django.db import models
from django.utils import timezone
from django.core.validators import FileExtensionValidator

# Create your models here.


class ConsultationRequest(models.Model):
    """Model for students who have special/particular requirements and need custom consultation."""
    
    EXAM_CHOICES = [
        ('NEW', 'I am completely new to coding'),
        ('BASICS', 'I know a few basics'),
        ('TUTORIALS', 'I have completed small tutorials'),
        ('PROJECTS', 'I have built a few projects'),
        ('FOUNDATION', 'I want to strengthen my foundation'),
        ('OTHER', 'Other'),
    ]
    
    BUDGET_CHOICES = [
        ('LIVE', 'Live classes'),
        ('RECORDED', 'Recorded learning'),
        ('MIXED', 'A mix of both'),
        ('GUIDANCE', 'I would like guidance'),
    ]
    
    PREFERRED_STREAM_CHOICES = [
        ('WEB_DEV', 'Web development'),
        ('PYTHON_AUTO', 'Python and automation'),
        ('DATA_ANALYTICS', 'Data and analytics'),
        ('MOBILE_DEV', 'Mobile app development'),
        ('DSA', 'Problem solving and DSA'),
        ('OTHER', 'I am not sure yet'),
    ]
    
    URGENCY_CHOICES = [
        ('IMMEDIATE', 'As soon as possible'),
        ('THIS_WEEK', 'This week'),
        ('THIS_MONTH', 'This month'),
        ('EXPLORING', 'I am exploring options'),
    ]
    
    STATUS_CHOICES = [
        ('NEW', 'New'),
        ('IN_PROGRESS', 'In Progress'),
        ('CONTACTED', 'Contacted'),
        ('RESOLVED', 'Resolved'),
        ('CLOSED', 'Closed'),
    ]
    
    # Personal Information
    full_name = models.CharField(max_length=200, verbose_name='Full Name')
    email = models.EmailField(verbose_name='Email Address')
    phone = models.CharField(max_length=20, verbose_name='Phone Number')
    city = models.CharField(max_length=100, verbose_name='City / District')
    state = models.CharField(max_length=100, verbose_name='State')
    
    # Academic Information
    exam_appeared = models.CharField(max_length=20, choices=EXAM_CHOICES, verbose_name='Current Coding Experience')
    rank_or_score = models.CharField(max_length=50, verbose_name='Prior Experience/Skills')
    preferred_stream = models.CharField(max_length=20, choices=PREFERRED_STREAM_CHOICES, verbose_name='Course of Interest')
    preferred_colleges = models.TextField(
        blank=True, null=True,
        verbose_name='Target Projects/Goals (if any)',
        help_text='List any specific apps or websites you want to build'
    )
    
    # Requirements
    budget_range = models.CharField(max_length=20, choices=BUDGET_CHOICES, verbose_name='Learning Preference')
    special_requirements = models.TextField(
        verbose_name='Tell us your learning goal',
        help_text='Describe the kind of support or guidance you need'
    )
    urgency = models.CharField(max_length=20, choices=URGENCY_CHOICES, verbose_name='Start Timeframe')
    
    # File Upload
    supporting_document = models.FileField(
        upload_to='class_documents/%Y/%m/',
        blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['pdf', 'jpg', 'jpeg', 'png', 'doc', 'docx'])],
        verbose_name='Upload Supporting Document (Optional)',
        help_text='Upload any prior projects or resumes (PDF, JPG, PNG, DOC — max 10 MB)'
    )
    
    # Metadata
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='NEW', verbose_name='Status')
    is_read = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.TextField(blank=True, null=True)
    
    # Admin
    admin_notes = models.TextField(blank=True, null=True, verbose_name='Internal Notes')
    assigned_to = models.CharField(max_length=100, blank=True, null=True, verbose_name='Assigned Counsellor')
    follow_up_date = models.DateField(blank=True, null=True, verbose_name='Follow-up Date')
    
    class Meta:
        ordering = ['-submitted_at']
        verbose_name = 'Consultation Request'
        verbose_name_plural = 'Consultation Requests'
    
    def __str__(self):
        return f"{self.full_name} – {self.get_exam_appeared_display()} ({self.submitted_at.strftime('%d %b %Y')})"
    
    def mark_as_read(self):
        self.is_read = True
        self.save()


class ContactSubmission(models.Model):
    INQUIRY_CHOICES = [
        ('COURSE_CHOICE', 'Choosing a coding course'),
        ('PRICING_ENROLL', 'Course pricing or enrollment'),
        ('SCHEDULE', 'Live class schedule'),
        ('GUIDANCE', 'Learning path guidance'),
        ('PLANS_BUNDLES', 'Learning plans and bundles'),
        ('PARTNERSHIP', 'Institution partnership'),
        ('COLLABORATION', 'Collaboration'),
        ('TECH_SUPPORT', 'Technical support'),
        ('GENERAL', 'General question'),
        ('OTHER', 'Other'),
    ]
    
    # Basic Information
    full_name = models.CharField(max_length=200)
    email = models.EmailField()
    phone = models.CharField(max_length=20)
    inquiry_type = models.CharField(max_length=30, choices=INQUIRY_CHOICES, verbose_name='Inquiry Type')
    message = models.TextField()
    
    # Optional Document
    supporting_document = models.FileField(
        upload_to='contact_documents/%Y/%m/',
        blank=True,
        null=True,
        help_text='PDF, JPG, PNG up to 5 MB'
    )
    
    # Metadata
    is_read = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.TextField(blank=True, null=True)
    
    # Admin Notes
    admin_notes = models.TextField(blank=True, null=True)
    assigned_to = models.CharField(max_length=100, blank=True, null=True)
    
    class Meta:
        ordering = ['-submitted_at']
        verbose_name = 'Contact Submission'
        verbose_name_plural = 'Contact Submissions'
    
    def __str__(self):
        return f"{self.full_name} - {self.get_inquiry_type_display()} ({self.submitted_at.strftime('%Y-%m-%d')})"
    
    def mark_as_read(self):
        self.is_read = True
        self.save()

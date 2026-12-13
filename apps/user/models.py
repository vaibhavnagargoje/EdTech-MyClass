from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from django.db.models.signals import post_save
from django.dispatch import receiver
from datetime import timedelta
import secrets
import uuid

class OTPVerification(models.Model):
    """A registration waiting for the code we sent by email."""
    MAX_ATTEMPTS = 5
    LIFETIME = timedelta(minutes=5)
    RESEND_AFTER = timedelta(seconds=60)

    email= models.EmailField()
    username= models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=128, help_text="Hashed, never the real password")
    first_name = models.CharField(max_length=50, blank=True)
    last_name = models.CharField(max_length=50, blank=True)
    otp = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0, help_text="Wrong codes entered so far")

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + self.LIFETIME
        super().save(*args, **kwargs)

    def is_expired(self):
        return timezone.now() > self.expires_at

    def is_locked(self):
        return self.attempts >= self.MAX_ATTEMPTS

    def can_resend(self):
        sent_at = self.expires_at - self.LIFETIME
        return timezone.now() >= sent_at + self.RESEND_AFTER

    def renew_code(self):
        """Set a fresh code that replaces the previous one."""
        self.otp = f'{secrets.randbelow(1_000_000):06d}'
        self.expires_at = timezone.now() + self.LIFETIME
        self.attempts = 0

    class Meta:
        db_table = 'otp_verification'
        verbose_name = 'OTP Verification'

class PasswordResetToken(models.Model):
    email = models.EmailField()
    token = models.CharField(max_length=255, unique= True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = str(uuid.uuid4())
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(hours=1)
        super().save(*args, **kwargs)

    def is_expired(self):
        return timezone.now() > self.expires_at

    def is_valid(self):
        return not self.used and not self.is_expired()    

    class Meta:
        db_table = 'password_reset_token'
        verbose_name = 'Password Reset Token'
        verbose_name_plural = 'Password Reset Tokens'

class Role(models.Model):
    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('reviewer', 'Reviewer'),
        ('super_admin', 'Super Admin'),
        ('content_editor', 'Content Editor'),
        ('moderator', 'Moderator'),
        ('user', 'Regular User'),
    ]
    
    name = models.CharField(max_length=20, choices=ROLE_CHOICES, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return self.get_name_display()
    
    class Meta:
        db_table = 'user_roles'
        verbose_name = 'Role'
        verbose_name_plural = 'Roles'

class Profile(models.Model):
    GENDER_CHOICES = [
        ('male', 'Male'),
        ('female', 'Female'),
        ('other', 'Other'),
        ('prefer_not_to_say', 'Prefer not to say'),
    ]
    
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    
    # User Type Permissions - Checkbox approach
    is_admin = models.BooleanField(default=False, help_text="Can manage user and system settings")
    is_reviewer = models.BooleanField(default=False, help_text="Can review and approve content")
    is_super_admin = models.BooleanField(default=False, help_text="Has all permissions")
    is_content_editor = models.BooleanField(default=False, help_text="Can create and edit content")
    
    # Personal Information
    phone_number = models.CharField(max_length=15, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, choices=GENDER_CHOICES, blank=True)
    
    # Address Information
    address = models.CharField(max_length=500, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, blank=True)
    pin_code = models.CharField(max_length=10, blank=True)
    
    # Profile Information
    bio = models.TextField(blank=True, max_length=500)
    profile_picture = models.ImageField(upload_to='profile_pics/', blank=True, null=True)
    website = models.URLField(blank=True)
    
    # System Information
    is_verified = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.user.username}'s Profile"
    
    def get_user_types(self):
        types = []
        if self.is_super_admin:
            types.append("Super Admin")
        if self.is_admin:
            types.append("Admin")
        if self.is_reviewer:
            types.append("Reviewer")
        if self.is_content_editor:
            types.append("Content Editor")
        return ", ".join(types) if types else "Regular User"
    
    def get_full_address(self):
        address_parts = [
            self.address,
            self.city,
            self.state,
            self.country,
            self.pin_code
        ]
        return ", ".join([part for part in address_parts if part])
    
    def is_reviewer_user(self):
        """Check if user has reviewer permissions"""
        return self.is_reviewer or self.is_super_admin
    
    class Meta:
        db_table = 'user_profile'
        verbose_name = 'User Profile'
        verbose_name_plural = 'User Profiles'

@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(user=instance)

@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    if hasattr(instance, 'profile'):
        instance.profile.save()
    else:
        Profile.objects.create(user=instance)
from datetime import date

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from .models import Profile

MAX_PICTURE_SIZE = 2 * 1024 * 1024  # 2 MB


class StyledFormMixin:
    """Give every field the shared input style."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'app-input'


class NewPasswordForm(StyledFormMixin, SetPasswordForm):
    """Choose a new password after opening the reset link."""


class ChangePasswordForm(StyledFormMixin, PasswordChangeForm):
    """Change the password while signed in."""


class RegisterForm(StyledFormMixin, forms.Form):
    first_name = forms.CharField(max_length=50, widget=forms.TextInput(attrs={'autocomplete': 'given-name'}))
    last_name = forms.CharField(max_length=50, required=False, widget=forms.TextInput(attrs={'autocomplete': 'family-name'}))
    # The email is also the username, which Django limits to 150 characters.
    email = forms.EmailField(max_length=150, widget=forms.EmailInput(attrs={'autocomplete': 'email'}))
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
        help_text='At least 8 characters. Avoid common passwords.',
    )

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
            raise ValidationError('An account with this email already exists. Please sign in.')
        return email

    def clean(self):
        data = super().clean()
        password = data.get('password')
        if password:
            person = User(
                username=data.get('email', ''),
                email=data.get('email', ''),
                first_name=data.get('first_name', ''),
                last_name=data.get('last_name', ''),
            )
            try:
                password_validation.validate_password(password, person)
            except ValidationError as error:
                self.add_error('password', error)
        return data


class ProfileForm(StyledFormMixin, forms.ModelForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150, required=False)
    phone_number = forms.CharField(
        max_length=15,
        required=False,
        validators=[RegexValidator(r'^\+?[0-9][0-9 \-]{6,14}$', 'Enter a valid phone number, for example 9876543210.')],
        widget=forms.TextInput(attrs={'type': 'tel', 'autocomplete': 'tel', 'placeholder': '9876543210'}),
    )
    website = forms.URLField(
        required=False,
        assume_scheme='https',
        widget=forms.URLInput(attrs={'placeholder': 'https://'}),
    )

    class Meta:
        model = Profile
        fields = [
            'profile_picture', 'phone_number', 'date_of_birth', 'gender',
            'address', 'city', 'state', 'pin_code', 'country', 'bio', 'website',
        ]
        widgets = {
            'profile_picture': forms.FileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}),
            'date_of_birth': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'bio': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].initial = self.instance.user.first_name
        self.fields['last_name'].initial = self.instance.user.last_name
        self.fields['gender'].choices = [('', 'Select'), *Profile._meta.get_field('gender').choices]

    @property
    def has_extra_errors(self):
        """True when the folded "More details" section contains an error."""
        return any(name in self.errors for name in (
            'address', 'city', 'state', 'pin_code', 'country', 'bio', 'website',
        ))

    def clean_date_of_birth(self):
        value = self.cleaned_data['date_of_birth']
        if value and not date(1900, 1, 1) <= value <= date.today():
            raise ValidationError('Enter a real date of birth.')
        return value

    def clean_website(self):
        website = self.cleaned_data['website']
        if website and not website.lower().startswith(('http://', 'https://')):
            raise ValidationError('Enter a web address that starts with https://')
        return website

    def clean_profile_picture(self):
        picture = self.cleaned_data.get('profile_picture')
        # A new upload has an image format; the picture saved earlier does not.
        image = getattr(picture, 'image', None)
        if image is not None:
            if image.format not in ('JPEG', 'PNG', 'WEBP'):
                raise ValidationError('Please upload a JPG, PNG or WebP picture.')
            if picture.size > MAX_PICTURE_SIZE:
                raise ValidationError('Please upload a picture smaller than 2 MB.')
        return picture

    def save(self, commit=True):
        user = self.instance.user
        user.first_name = self.cleaned_data['first_name']
        user.last_name = self.cleaned_data['last_name']
        # Saving a user also saves its profile, so the user goes first.
        user.save(update_fields=['first_name', 'last_name'])
        return super().save(commit)


class DeleteAccountForm(StyledFormMixin, forms.Form):
    password = forms.CharField(strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        password = self.cleaned_data['password']
        if not self.user.check_password(password):
            raise ValidationError('This password is not correct.')
        return password

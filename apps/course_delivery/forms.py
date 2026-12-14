from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator

from apps.user.forms import StyledFormMixin

from .models import Doubt, Submission

MAX_SUBMISSION_SIZE = 10 * 1024 * 1024  # 10 MB
# No html or svg: a browser would run scripts inside them on our own address.
SUBMISSION_TYPES = ['zip', 'pdf', 'txt', 'py', 'ipynb', 'java', 'c', 'cpp', 'jpg', 'jpeg', 'png']


class SubmissionForm(StyledFormMixin, forms.ModelForm):
    link = forms.URLField(
        required=False, max_length=200, assume_scheme='https',
        widget=forms.URLInput(attrs={'placeholder': 'https://github.com/your-name/your-project'}),
    )
    file = forms.FileField(
        required=False,
        validators=[FileExtensionValidator(SUBMISSION_TYPES)],
        widget=forms.FileInput(attrs={'accept': ','.join(f'.{ext}' for ext in SUBMISSION_TYPES)}),
    )

    class Meta:
        model = Submission
        fields = ['link', 'file', 'note']
        widgets = {'note': forms.Textarea(attrs={'rows': 4})}

    def clean_file(self):
        file = self.cleaned_data.get('file')
        if isinstance(file, UploadedFile) and file.size > MAX_SUBMISSION_SIZE:
            raise forms.ValidationError('The file must be under 10 MB.')
        return file

    def clean(self):
        data = super().clean()
        if not self.errors and not data.get('link') and not data.get('file'):
            raise forms.ValidationError('Add a link or a file.')
        return data


class DoubtForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Doubt
        fields = ['module', 'question']
        widgets = {
            'question': forms.Textarea(attrs={
                'rows': 4, 'placeholder': 'What are you stuck on? Paste your code or the error message too.',
            }),
        }

    def __init__(self, *args, course, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['module'].queryset = course.modules.all()
        self.fields['module'].label_from_instance = lambda module: module.title
        self.fields['module'].empty_label = 'The whole course'

from django import forms
from .models import StudentReview

class StudentReviewForm(forms.ModelForm):
    class Meta:
        model = StudentReview
        fields = ['student_name', 'student_title', 'rating', 'content', 'student_image']
        widgets = {
            'student_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 rounded-lg border border-gray-300 focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 transition text-sm',
                'placeholder': 'e.g. Rahul Sharma'
            }),
            'student_title': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 rounded-lg border border-gray-300 focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 transition text-sm',
                'placeholder': 'e.g. Python Full Stack Student'
            }),
            'rating': forms.Select(
                choices=[(i, f"{i} Stars") for i in range(5, 0, -1)],
                attrs={
                    'class': 'w-full px-4 py-3 rounded-lg border border-gray-300 focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 transition text-sm'
                }
            ),
            'content': forms.Textarea(attrs={
                'class': 'w-full px-4 py-3 rounded-lg border border-gray-300 focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 transition text-sm resize-none',
                'rows': 4,
                'placeholder': 'Share your experience learning with MyClass...'
            }),
            'student_image': forms.ClearableFileInput(attrs={
                'class': 'w-full text-sm text-gray-500 file:mr-4 file:py-2.5 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100 transition cursor-pointer',
                'accept': '.jpg,.jpeg,.png'
            })
        }

    def clean_student_image(self):
        image = self.cleaned_data.get('student_image')
        if image:
            if image.size > 2 * 1024 * 1024:
                raise forms.ValidationError('Photo size must be under 2 MB.')
            allowed_extensions = ['.jpg', '.jpeg', '.png']
            ext = '.' + image.name.lower().rsplit('.', 1)[-1]
            if ext not in allowed_extensions:
                raise forms.ValidationError('Only JPG, JPEG, and PNG files are allowed.')
        return image

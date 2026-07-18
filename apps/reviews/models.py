from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator

class StudentReview(models.Model):
    student_name = models.CharField(max_length=200, verbose_name="Student Name")
    student_title = models.CharField(max_length=200, blank=True, help_text="e.g. Python Full Stack Student, or Job Title")
    rating = models.IntegerField(
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        verbose_name="Rating (1-5)"
    )
    content = models.TextField(verbose_name="Review Content")
    student_image = models.ImageField(upload_to='testimonials/', blank=True, null=True, verbose_name="Student Photo")
    is_featured = models.BooleanField(default=False, verbose_name="Show on Homepage")
    is_active = models.BooleanField(default=True, verbose_name="Approved / Active")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'student_reviews'
        verbose_name = 'Student Review'
        verbose_name_plural = 'Student Reviews'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.student_name} - {self.rating} Stars"

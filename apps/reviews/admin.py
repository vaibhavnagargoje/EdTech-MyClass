from django.contrib import admin
from .models import StudentReview

@admin.register(StudentReview)
class StudentReviewAdmin(admin.ModelAdmin):
    list_display = ['student_name', 'student_title', 'rating', 'is_featured', 'is_active', 'created_at']
    list_filter = ['rating', 'is_featured', 'is_active']
    search_fields = ['student_name', 'student_title', 'content']
    list_editable = ['is_featured', 'is_active']
    actions = ['approve_reviews', 'reject_reviews']

    def approve_reviews(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} review(s) successfully approved.')
    approve_reviews.short_description = "Approve selected reviews"

    def reject_reviews(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} review(s) set to inactive.')
    reject_reviews.short_description = "Reject/Deactivate selected reviews"

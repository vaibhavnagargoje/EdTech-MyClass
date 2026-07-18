from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from django.utils.text import slugify

class BlogPost(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('published', 'Published'),
    ]

    title = models.CharField(max_length=250)
    slug = models.SlugField(max_length=250, unique=True, blank=True)
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name='blog_posts')
    content = models.TextField(help_text="Write your blog content here. Supports HTML/Markdown.")
    excerpt = models.TextField(blank=True, help_text="A short summary of the post")
    featured_image = models.ImageField(upload_to='blog/images/', blank=True, null=True)
    
    # Video support (YouTube and File upload)
    youtube_url = models.URLField(blank=True, null=True, verbose_name="YouTube Video URL", help_text="e.g. https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    video_file = models.FileField(upload_to='blog/videos/', blank=True, null=True, verbose_name="Or Upload Custom Video")
    
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft')
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'blog_posts'
        verbose_name = 'Blog Post'
        verbose_name_plural = 'Blog Posts'
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            # Simple fallback to unique slug prefix in case of clash
            import uuid
            base_slug = slugify(self.title)
            if BlogPost.objects.filter(slug=base_slug).exists():
                self.slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"
            else:
                self.slug = base_slug
        super().save(*args, **kwargs)

    @property
    def youtube_id(self):
        """Extracts the YouTube ID from a watch or share link"""
        if not self.youtube_url:
            return None
        import re
        pattern = r'(?:https?://)?(?:www\.)?(?:youtube\.com/(?:watch\?v=|embed/)|youtu\.be/)([a-zA-Z0-9_-]{11})'
        match = re.search(pattern, self.youtube_url)
        return match.group(1) if match else None

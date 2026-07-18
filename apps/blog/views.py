from django.shortcuts import render, get_object_or_404
from .models import BlogPost

def blog_list(request):
    posts = BlogPost.objects.filter(status='published').order_by('-created_at')
    featured_posts = BlogPost.objects.filter(status='published', is_featured=True).order_by('-created_at')[:3]
    context = {
        'posts': posts,
        'featured_posts': featured_posts,
    }
    return render(request, 'blog/blog_list.html', context)

def blog_detail(request, slug):
    post = get_object_or_404(BlogPost, slug=slug, status='published')
    recent_posts = BlogPost.objects.filter(status='published').exclude(id=post.id).order_by('-created_at')[:3]
    context = {
        'post': post,
        'recent_posts': recent_posts,
    }
    return render(request, 'blog/blog_detail.html', context)

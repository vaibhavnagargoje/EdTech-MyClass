from django.shortcuts import render, redirect
from django.contrib import messages
from .models import StudentReview
from .forms import StudentReviewForm

def review_list(request):
    reviews = StudentReview.objects.filter(is_active=True).order_by('-created_at')
    
    if request.method == 'POST':
        form = StudentReviewForm(request.POST, request.FILES)
        if form.is_valid():
            review = form.save(commit=False)
            review.is_active = False # require admin review
            review.save()
            messages.success(request, 'Thank you! Your review has been submitted and will show up once approved.')
            return redirect('reviews:review_list')
        else:
            messages.error(request, 'Please correct the errors in the form.')
    else:
        form = StudentReviewForm()
        
    context = {
        'reviews': reviews,
        'form': form,
    }
    return render(request, 'reviews/review_list.html', context)

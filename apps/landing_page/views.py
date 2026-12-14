from django.shortcuts import render, redirect
from django.urls import reverse
from django.contrib import messages
from .forms import ContactForm
from apps.products.models import MyProducts, BundledPlan
from apps.reviews.models import StudentReview

# Topics on the home page. A card opens the first active course whose name contains
# "course_name". Without such a course it opens the list of all courses.
LEARNING_PATHS = [
    {
        'title': 'C/C++ & Data Structures', 'icon': 'fas fa-terminal', 'course_name': 'C Programming',
        'text': 'Master core programming logic, algorithms, memory management, pointers, and competitive programming foundations.',
    },
    {
        'title': 'Java Full Stack', 'icon': 'fas fa-cubes', 'course_name': 'Java Full Stack',
        'text': 'Build enterprise-grade web applications using Java, Spring Boot, Hibernate, SQL databases, and microservices.',
    },
    {
        'title': 'Python Full Stack', 'icon': 'fab fa-python', 'course_name': 'Python Full Stack',
        'text': 'Develop rapid web applications, REST APIs, AI features, and backend servers using Python, Django, FastAPI, and React.',
    },
    {
        'title': 'AI Apps & DevOps', 'icon': 'fas fa-brain', 'course_name': 'DevOps',
        'text': 'Build apps with AI models using co-pilots (Antigravity, Codex, Grok, AI Studio), and deploy them with Docker, CI/CD, and Cloud.',
    },
]


def get_learning_paths():
    courses = list(MyProducts.objects.filter(is_active=True).order_by('display_order'))
    return [
        {**path, 'course': next((c for c in courses if path['course_name'].lower() in c.name.lower()), None)}
        for path in LEARNING_PATHS
    ]


def index(request):
    bundles = BundledPlan.objects.filter(is_active=True, is_featured=True).order_by('display_order')
    products = MyProducts.objects.filter(is_active=True, is_featured=True).select_related('exam_type').order_by('display_order')
    homepage_reviews = StudentReview.objects.filter(is_active=True).order_by('-created_at')[:10]
    context = {
        'products': products[:3],
        'bundled_plans': bundles[:3],
        'homepage_reviews': homepage_reviews,
        'learning_paths': get_learning_paths(),
    }
    return render(request, 'landing_page/index.html', context)


def about_us(request):
    return render(request, 'landing_page/about_us.html')

def careers(request):
    return render(request, 'landing_page/careers.html')

def batches_and_explore(request):
    context = {
        'products': MyProducts.objects.filter(is_active=True).select_related('category').order_by('display_order'),
        'bundled_plans': BundledPlan.objects.filter(is_active=True).order_by('display_order'),
    }
    return render(request, 'landing_page/batches-and-explore.html', context)

def get_contact_initial(request):
    """Fill in what we already know, for example for "Get help" on My Purchases."""
    if not request.user.is_authenticated:
        return {}
    initial = {'full_name': request.user.get_full_name(), 'email': request.user.email}
    order = request.user.orders.filter(order_id=request.GET.get('order', '')).first()
    if order:
        initial['inquiry_type'] = 'PRICING_ENROLL'
        initial['message'] = f'Order ID: {order.order_id}\nCourse: {order.item}\n\n'
    return initial


def contact(request):
    form = ContactForm(request.POST or None, request.FILES or None, initial=get_contact_initial(request))
    if request.method == 'POST':
        if form.is_valid():
            contact_submission = form.save(commit=False)
            contact_submission.phone = ''
            contact_submission.ip_address = get_client_ip(request)
            contact_submission.user_agent = request.META.get('HTTP_USER_AGENT', '')[:500]
            contact_submission.save()
            messages.success(
                request,
                f'Thank you, {contact_submission.full_name}. Your message has been received. We will reply by email.'
            )
            return redirect('landing_page:contact')
        else:
            messages.error(request, 'Please check the highlighted fields and try again.')
    
    return render(request, 'landing_page/contact.html', {'form': form})


def privacy_policy(request):
    return render(request, 'landing_page/privacy_policy.html')

def terms_of_service(request):
    return render(request, 'landing_page/terms_of_service.html')


def get_client_ip(request):
    """Helper function to get client IP address"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip

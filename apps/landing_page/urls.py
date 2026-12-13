from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = 'landing_page'

urlpatterns = [
    # Define your URL patterns here
    path('', views.index, name='index'),
    path('about-us/',views.about_us, name='about_us'),
    path('careers/',views.careers, name='careers'),
    path('batches-and-explore/',views.batches_and_explore, name='batches_and_explore'),
    path('contact/', views.contact, name='contact'),
    path('consultation/', RedirectView.as_view(pattern_name='landing_page:contact'), name='consultation_request'),
    path('privacy-policy/', views.privacy_policy, name='privacy_policy'),
    path('terms-of-service/', views.terms_of_service, name='terms_of_service'),
]

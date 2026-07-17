# add pah and also give name for app 
from django.urls import path,include
from . import views

app_name = 'landing_page'

urlpatterns = [
    # Define your URL patterns here
    path('', views.index, name='index'),
    path('about-us/',views.about_us, name='about_us'),
    path('careers/',views.careers, name='careers'),
    path('batches-and-explore/',views.batches_and_explore, name='batches_and_explore'),
    path('contact/', views.contact, name='contact'),
    path('consultation/', views.consultation_request, name='consultation_request'),
    path('privacy-policy/', views.privacy_policy, name='privacy_policy'),
    path('terms-of-service/', views.terms_of_service, name='terms_of_service'),
]
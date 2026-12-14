
from django.urls import path

from . import views_authentication


app_name = 'app'

urlpatterns = [
    path('register/', views_authentication.register_view, name='register'),
]

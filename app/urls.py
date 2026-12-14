
from django.urls import path

from .views import views_authentication, views_merchant, views_profile


app_name = 'app'

urlpatterns = [
    path('login/', views_authentication.login_view, name='login'),
    path('logout/', views_authentication.logout_view, name='logout'),
    path('account/profile/', views_profile.profile_view, name='profile'),
    path('dashboard/', views_merchant.dashboard_view, name='merchant_dashboard'),
    path('dashboard/<slug:store_slug>/', views_merchant.dashboard_view, name='store_dashboard'),
    path('dashboard/<slug:store_slug>/customers/', views_merchant.dashboard_customers_view, name='dashboard_customers'),
    path('dashboard/<slug:store_slug>/settings/', views_merchant.dashboard_settings_view, name='dashboard_settings'),
    path('register/', views_authentication.register_view, name='register'),
    path('register/verify/', views_authentication.confirm_email_view, name='confirm_email'),

]

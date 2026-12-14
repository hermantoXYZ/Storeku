from django.urls import include, path

from app import views_customer, views_store


storefront_patterns = [
    path('', views_store.storefront_home_view, name='home'),
    path('register/', views_customer.customer_register_view, name='register'),
    path('register/verify/', views_customer.customer_verify_view, name='verify'),
    path('login/', views_customer.customer_login_view, name='login'),
    path('logout/', views_customer.customer_logout_view, name='logout'),
]

urlpatterns = [path('', include((storefront_patterns, 'storefront')))]

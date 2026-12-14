
from django.urls import path

from .views import views_authentication, views_merchant, views_products, views_profile
from .views.views_product_classification import product_classification_view
from .views_admin import PlatformLoginView, admin_dashboard_view, admin_directory_view, admin_logout_view
from .views_customer import choose_store_view


app_name = 'app'

urlpatterns = [
    path('admin-panel/', admin_dashboard_view, name='admin_dashboard'),
    path('admin-panel/login/', PlatformLoginView.as_view(), name='admin_login'),
    path('admin-panel/logout/', admin_logout_view, name='admin_logout'),
    path('admin-panel/<slug:section>/', admin_directory_view, name='admin_directory'),
    path('login/', views_authentication.login_view, name='login'),
    path('logout/', views_authentication.logout_view, name='logout'),
    path('account/profile/', views_profile.profile_view, name='profile'),
    path('dashboard/', views_merchant.dashboard_view, name='merchant_dashboard'),
    path('dashboard/<slug:store_slug>/', views_merchant.dashboard_view, name='store_dashboard'),
    path('dashboard/<slug:store_slug>/customers/', views_merchant.dashboard_customers_view, name='dashboard_customers'),
    path('dashboard/<slug:store_slug>/settings/', views_merchant.dashboard_settings_view, name='dashboard_settings'),
    path('dashboard/<slug:store_slug>/publish/', views_merchant.publish_store_view, name='publish_store'),
    path('dashboard/<slug:store_slug>/products/', views_products.product_list_view, name='product_list'),
    path('dashboard/<slug:store_slug>/products/add/', views_products.product_add_view, name='product_add'),
    path('dashboard/<slug:store_slug>/products/<uuid:product_id>/', views_products.product_edit_view, name='product_edit'),
    path('dashboard/<slug:store_slug>/products/<slug:kind>/', product_classification_view, name='product_classification'),
    path('dashboard/<slug:store_slug>/products/<slug:kind>/<uuid:entry_id>/', product_classification_view, name='product_classification_edit'),
    path('register/', choose_store_view, name='customer_register'),
    path('merchant/register/', views_authentication.register_view, name='register'),
    path('merchant/register/verify/', views_authentication.confirm_email_view, name='confirm_email'),
    path('register/verify/', views_authentication.confirm_email_view, name='legacy_merchant_verification'),

]

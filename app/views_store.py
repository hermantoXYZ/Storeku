from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from app.services.customer_authentication import CUSTOMER_STORE


@never_cache
@require_safe
def storefront_home_view(request):
    customer = None
    if request.user.is_authenticated and request.session.get(CUSTOMER_STORE) == str(request.store.pk):
        customer = request.store.customers.select_related('user').filter(
            user=request.user, status='active', user__is_active=True, user__profile__email_verified_at__isnull=False,
        ).first()
    return render(request, 'storefront/home.html', {'customer': customer})

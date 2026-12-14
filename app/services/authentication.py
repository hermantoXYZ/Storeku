import uuid

from django.db import transaction
from django.utils import timezone

from app.models import Merchant, UserProfile


@transaction.atomic
def register_merchant(form):
    """Create User, UserProfile, and Merchant from a validated MerchantRegisterForm."""
    email = form.cleaned_data['email']

    user = form.save(commit=False)
    user.email = email
    user.username = email if len(email) <= 150 else uuid.uuid4().hex
    user.save()

    UserProfile.objects.create(
        user=user,
        phone=form.cleaned_data['phone'],
        terms_accepted_at=timezone.now() if form.cleaned_data.get('terms') else None,
    )

    Merchant.objects.create(user=user)

    return user

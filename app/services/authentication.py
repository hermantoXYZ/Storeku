
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from app.models import UserProfile, Merchant, Store


User = get_user_model()


# ==================================================
# REGISTER STORE
# ==================================================

@transaction.atomic
def register_store(data, password, logo=None):

    email = data['email'].strip().lower()

    if User.objects.filter(email__iexact=email).exists():
        raise ValidationError('Email sudah terdaftar. Masuk atau lanjutkan verifikasi email.', code='email_in_use')

    if Store.objects.filter(slug__iexact=data['slug']).exists():
        raise ValidationError('Subdomain sudah digunakan.')

    # CREATE USER
    user = User.objects.create_user(
        username=f'user_{uuid.uuid4().hex}',
        email=email,
        password=password
    )

    # CREATE USER PROFILE
    profile, created = UserProfile.objects.get_or_create(user=user)

    profile.phone = data['phone']
    profile.terms_accepted_at = timezone.now()
    profile.terms_version = '1.0'
    profile.save()

    # CREATE MERCHANT
    merchant = Merchant.objects.create(
        user=user,
        status=Merchant.Status.PENDING,
        onboarding_completed=False
    )

    # CREATE STORE
    store = Store(
        merchant=merchant,
        name=data['name'],
        slug=data['slug'],
        phone=data['phone'],
        email=email,
        description=data.get('description', ''),
        logo=logo,
        status=Store.Status.DRAFT
    )

    store.full_clean()
    store.save()

    return store

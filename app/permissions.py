from django.conf import settings
from django.db.models import Exists, OuterRef, Q

from app.models import ROLE_CHOICES, Store, StoreMember


def active_store_memberships(user):
    return StoreMember.objects.filter(user=user, status='active', role__in=dict(ROLE_CHOICES))


def pending_merchant_store(user):
    return Store.objects.filter(
        merchant__user=user,
        merchant__status='pending',
        status='draft',
    ).first()


def accessible_stores(user):
    if not user.is_authenticated or not user.is_active:
        return Store.objects.none()

    profile = getattr(user, 'profile', None)
    if profile is None or not profile.is_email_verified:
        return Store.objects.none()

    return _store_access(user)


def can_verify_merchant_email(user):
    if not user.is_active or not user.has_usable_password():
        return False

    profile = getattr(user, 'profile', None)
    if profile is not None and profile.is_email_verified:
        return False

    return _store_access(user).exists() or pending_merchant_store(user) is not None


def _store_access(user):
    owned_stores = Store.objects.filter(merchant__user=user)
    owner_access = Q(
        merchant__user=user,
        merchant__status='active',
        status__in=('active', 'draft'),
    )

    if settings.DEBUG and settings.ALLOW_PENDING_MERCHANT_ONBOARDING:
        owner_access |= Q(
            merchant__user=user,
            merchant__status='pending',
            status='draft',
        )

    membership = active_store_memberships(user).filter(store=OuterRef('pk'))
    operator_access = Q(
        ~Exists(owned_stores),
        Exists(membership),
        merchant__status='active',
        merchant__user__is_active=True,
        status='active',
    )

    return Store.objects.filter(owner_access | operator_access)

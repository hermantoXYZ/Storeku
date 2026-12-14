from django.conf import settings
from django.db.models import Exists, OuterRef, Q

from app.models import Merchant, Store, StoreMember, StoreRole


def active_store_memberships(user):
    return StoreMember.objects.filter(user=user, status=StoreMember.Status.ACTIVE, role__in=StoreRole.values)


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

    return _store_access(user).exists() or Store.objects.filter(
        merchant__user=user,
        merchant__status=Merchant.Status.PENDING,
        status=Store.Status.DRAFT,
    ).exists()


def _store_access(user):
    owned_stores = Q(merchant__user=user)
    owner_access = owned_stores & Q(
        merchant__status=Merchant.Status.ACTIVE,
        status__in=(Store.Status.ACTIVE, Store.Status.DRAFT),
    )

    if settings.DEBUG and settings.ALLOW_PENDING_MERCHANT_ONBOARDING:
        owner_access |= owned_stores & Q(
            merchant__status=Merchant.Status.PENDING,
            merchant__onboarding_completed=False,
            status=Store.Status.DRAFT,
        )

    membership = active_store_memberships(user).filter(store=OuterRef('pk'))
    operator_access = Q(
        Exists(membership),
        merchant__status=Merchant.Status.ACTIVE,
        merchant__user__is_active=True,
        status=Store.Status.ACTIVE,
    )

    return Store.objects.filter(owner_access | operator_access)

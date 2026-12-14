from django.core.exceptions import PermissionDenied
from django.http import Http404

from app.models import Merchant, Store, StoreRole
from app.permissions import accessible_stores, active_store_memberships


def dashboard_context(user, store_slug, section, *, require_store=True):
    stores = list(accessible_stores(user).select_related('merchant'))
    if store_slug is not None:
        store = next((item for item in stores if item.slug == store_slug), None)
        if store is None:
            raise Http404
    elif stores:
        store = min(stores, key=lambda item: (item.merchant.user_id != user.pk, item.status != Store.Status.ACTIVE))
    elif require_store:
        raise PermissionDenied
    else:
        return {'section': section, 'role_label': 'Akun Storeku.id'}

    is_owner = store.merchant.user_id == user.pk
    if is_owner:
        role = None
        role_label = 'Pemilik toko'
    else:
        role = active_store_memberships(user).filter(store=store).values_list('role', flat=True).first()
        if role is None:
            raise PermissionDenied
        role_label = StoreRole(role).label

    merchant_active = store.merchant.status == Merchant.Status.ACTIVE
    can_manage_store = merchant_active and (is_owner or role == StoreRole.ADMIN)
    return {
        'stores': stores,
        'store': store,
        'store_role': role,
        'role_label': role_label,
        'section': section,
        'can_manage_store': can_manage_store,
        'can_view_customers': can_manage_store or (merchant_active and role == StoreRole.CUSTOMER_SUPPORT),
        'has_pending_store': not merchant_active,
        'store_status': 'Aktif' if store.status == Store.Status.ACTIVE else 'Draf',
    }


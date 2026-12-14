from django.core.exceptions import PermissionDenied
from django.http import Http404

from app.permissions import accessible_stores, active_store_memberships


def dashboard_context(user, store_slug, section, *, require_store=True):
    stores = list(accessible_stores(user).select_related('merchant'))
    if store_slug is not None:
        store = next((item for item in stores if item.slug == store_slug), None)
        if store is None:
            raise Http404
    elif stores:
        store = stores[0]
    elif require_store:
        raise PermissionDenied
    else:
        return {'section': section, 'role_label': 'Akun Storeku.id'}

    is_owner = store.merchant.user_id == user.pk
    if is_owner:
        role = None
        role_label = 'Pemilik toko'
    else:
        membership = active_store_memberships(user).filter(store=store).first()
        if membership is None:
            raise PermissionDenied
        role = membership.role
        role_label = membership.get_role_display()

    merchant_active = store.merchant.status == 'active'
    can_manage_store = merchant_active and (is_owner or role == 'admin')
    return {
        'stores': stores,
        'store': store,
        'store_role': role,
        'role_label': role_label,
        'section': section,
        'can_manage_store': can_manage_store,
        'can_view_products': can_manage_store or (merchant_active and role == 'warehouse'),
        'can_view_customers': can_manage_store or (merchant_active and role == 'customer_support'),
        'has_pending_store': not merchant_active,
        'store_status': 'Aktif' if store.status == 'active' else 'Draf',
    }


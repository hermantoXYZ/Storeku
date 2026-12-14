from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils import timezone

from app.decorators_merchant import merchant_required
from app.forms import StoreSettingsForm
from app.models import ROLE_CHOICES
from app.storefront import storefront_url


@merchant_required('overview')
def dashboard_view(request, context):
    store = context['store']
    metrics = []

    if context['can_view_customers']:
        customers = store.customers.all()
        counts = customers.aggregate(
            total=Count('pk'),
            active=Count('pk', filter=Q(status='active', user__is_active=True)),
        )
        metrics.extend([
            {'label': 'Pelanggan', 'value': counts['total']},
            {'label': 'Pelanggan aktif', 'value': counts['active']},
        ])
        context['recent_customers'] = customers.select_related('user').order_by('-created_at', 'pk')[:4]

    if context['can_manage_store']:
        operators = store.members.filter(status='active', user__is_active=True, role__in=dict(ROLE_CHOICES))
        invitations = store.invitations.filter(status='pending', expires_at__gt=timezone.now())
        metrics.extend([
            {'label': 'Operator aktif', 'value': operators.count()},
            {'label': 'Undangan terbuka', 'value': invitations.count()},
        ])

    context['metrics'] = metrics
    if store.status == 'active':
        context['storefront_url'] = storefront_url(request, store)
    return render(request, 'dashboard/index.html', context)


@merchant_required('overview', permission='can_manage_store', methods=('POST',))
def publish_store_view(request, context):
    store = context['store']
    if store.merchant.stores.filter(pk=store.pk, status='draft', merchant__status='active', merchant__user__is_active=True).update(status='active', updated_at=timezone.now()):
        messages.success(request, 'Toko sudah dipublikasikan. Pelanggan bisa membuat akun di subdomain toko.')
    return redirect('app:store_dashboard', store_slug=store.slug)


@merchant_required('customers', permission='can_view_customers')
def dashboard_customers_view(request, context):
    search = request.GET.get('q', '').strip()[:150]
    customers = context['store'].customers.select_related('user').order_by('-created_at', 'pk')
    if search:
        customers = customers.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(email__icontains=search)
            | Q(user__username__icontains=search)
        )

    context['search'] = search
    context['page'] = Paginator(customers, 20).get_page(request.GET.get('page'))
    return render(request, 'dashboard/customers.html', context)


@merchant_required('settings', permission='can_manage_store', methods=('GET', 'POST'))
def dashboard_settings_view(request, context):
    store = context['store']
    if request.method == 'POST':
        form = StoreSettingsForm(request.POST, request.FILES, instance=store)
        if form.is_valid():
            if form.has_changed():
                form.save(commit=False).save(update_fields=[*form.changed_data, 'updated_at'])
                messages.success(request, 'Pengaturan toko berhasil disimpan.')
            return redirect('app:dashboard_settings', store_slug=store.slug)
    else:
        form = StoreSettingsForm(instance=store)

    context['form'] = form
    return render(request, 'dashboard/settings.html', context)

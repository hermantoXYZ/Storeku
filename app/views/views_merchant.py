from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe

from app.forms import StoreSettingsForm
from app.models import Customer, StoreInvitation, StoreMember, StoreRole
from .dashboard_context import dashboard_context


@never_cache
@login_required
@require_safe
def dashboard_view(request, store_slug=None):
    context = dashboard_context(request.user, store_slug, 'overview')
    store = context['store']
    metrics = []

    if context['can_view_customers']:
        customers = store.customers.all()
        counts = customers.aggregate(
            total=Count('pk'),
            active=Count('pk', filter=Q(status=Customer.Status.ACTIVE, user__is_active=True)),
        )
        metrics.extend([
            {'label': 'Pelanggan', 'value': counts['total']},
            {'label': 'Pelanggan aktif', 'value': counts['active']},
        ])
        context['recent_customers'] = customers.select_related('user').order_by('-created_at', 'pk')[:4]

    if context['can_manage_store']:
        operators = store.members.filter(status=StoreMember.Status.ACTIVE, user__is_active=True, role__in=StoreRole.values)
        invitations = store.invitations.filter(status=StoreInvitation.Status.PENDING, expires_at__gt=timezone.now())
        metrics.extend([
            {'label': 'Operator aktif', 'value': operators.count()},
            {'label': 'Undangan terbuka', 'value': invitations.count()},
        ])

    context['metrics'] = metrics
    return render(request, 'dashboard/index.html', context)


@never_cache
@login_required
@require_safe
def dashboard_customers_view(request, store_slug):
    context = dashboard_context(request.user, store_slug, 'customers')
    if not context['can_view_customers']:
        raise PermissionDenied

    search = request.GET.get('q', '').strip()[:150]
    customers = context['store'].customers.select_related('user').order_by('-created_at', 'pk')
    if search:
        customers = customers.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(user__email__icontains=search)
            | Q(user__username__icontains=search)
        )

    context['search'] = search
    context['page'] = Paginator(customers, 20).get_page(request.GET.get('page'))
    return render(request, 'dashboard/customers.html', context)


@never_cache
@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def dashboard_settings_view(request, store_slug):
    context = dashboard_context(request.user, store_slug, 'settings')
    if not context['can_manage_store']:
        raise PermissionDenied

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

from django.contrib.auth import get_user_model, logout
from django.contrib.auth.views import LoginView
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy

from .decorators_admin import admin_required
from .forms import PlatformLoginForm
from .models import Customer, Store, StoreMember


User = get_user_model()


class PlatformLoginView(LoginView):
    template_name = 'dashboard/admin_login.html'
    authentication_form = PlatformLoginForm
    next_page = reverse_lazy('app:admin_dashboard')
    redirect_field_name = None


@admin_required(methods=('POST',))
def admin_logout_view(request):
    logout(request)
    return redirect('app:admin_login')


@admin_required
def admin_dashboard_view(request):
    stores = Store.objects.aggregate(
        total=Count('pk'),
        active=Count('pk', filter=Q(status='active')),
        draft=Count('pk', filter=Q(status='draft')),
        inactive=Count('pk', filter=Q(status='inactive')),
        suspended=Count('pk', filter=Q(status='suspended')),
    )
    context = {
        'is_platform_dashboard': True,
        'section': 'platform',
        'role_label': 'Superuser',
        'metrics': [
            {'label': 'Toko', 'value': stores['total']},
            {'label': 'Akun pengguna', 'value': User.objects.count()},
        ],
        'store_counts': {
            'Aktif': stores['active'],
            'Draf': stores['draft'],
            'Tidak aktif': stores['inactive'],
            'Ditangguhkan': stores['suspended'],
        },
        'recent_stores': Store.objects.order_by('-created_at', 'pk')[:5],
    }
    return render(request, 'dashboard/admin.html', context)


@admin_required
def admin_directory_view(request, section):
    if section == 'merchant':
        return redirect(reverse('app:admin_directory', args=['toko'], query=request.GET))

    query = request.GET.get('q', '').strip()[:150]
    if section == 'toko':
        heading = 'Toko'
        columns = ('Nama toko', 'Subdomain', 'Email pemilik', 'Status merchant', 'Status toko')
        records = Store.objects.select_related('merchant__user').order_by('-created_at', '-pk')
        if query:
            records = records.filter(
                Q(name__icontains=query)
                | Q(slug__icontains=query)
                | Q(merchant__user__email__icontains=query)
            )
    elif section == 'pengguna':
        heading = 'Pengguna'
        columns = ('Username', 'Email', 'Status')
        records = User.objects.select_related('customer').order_by('-date_joined', '-pk')
        if query:
            records = records.filter(
                Q(username__icontains=query)
                | Q(email__icontains=query)
                | Q(customer__email__icontains=query)
                | Q(first_name__icontains=query)
                | Q(last_name__icontains=query)
            )
    elif section == 'keanggotaan':
        heading = 'Keanggotaan toko'
        columns = ('Toko', 'Email anggota', 'Peran', 'Status')
        records = StoreMember.objects.select_related('store', 'user').order_by('-joined_at', '-pk')
        if query:
            records = records.filter(
                Q(store__name__icontains=query)
                | Q(user__email__icontains=query)
                | Q(display_name__icontains=query)
            )
    elif section == 'pelanggan':
        heading = 'Pelanggan'
        columns = ('Toko', 'Nama pelanggan', 'Email', 'Status')
        records = Customer.objects.select_related('store', 'user').order_by('-created_at', '-pk')
        if query:
            records = records.filter(
                Q(store__name__icontains=query)
                | Q(email__icontains=query)
                | Q(user__first_name__icontains=query)
                | Q(user__last_name__icontains=query)
                | Q(user__username__icontains=query)
            )
    else:
        raise Http404

    context = {
        'is_platform_dashboard': True,
        'section': section,
        'role_label': 'Superuser',
        'heading': heading,
        'columns': columns,
        'page': Paginator(records, 25).get_page(request.GET.get('page')),
        'search': query,
    }
    return render(request, 'dashboard/admin_directory.html', context)

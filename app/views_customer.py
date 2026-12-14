from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from app.forms import LoginForm, VerifyEmailForm
from app.forms_customer import CustomerRegisterForm
from app.services.customer_authentication import (
    CUSTOMER_STORE, CUSTOMER_VERIFICATION, otp_status, pending_customer,
    register_customer, send_customer_otp, verify_customer_otp,
)
from app.storefront import public_stores, storefront_url


@require_safe
def choose_store_view(request):
    path = reverse('storefront:register', urlconf='app.urls_storefront')
    stores = [(store.name, storefront_url(request, store, path)) for store in public_stores().order_by('name', 'slug')]
    return render(request, 'storefront/choose_store.html', {'stores': stores})


def _start_verification(request, customer):
    request.session.cycle_key()
    request.session[CUSTOMER_VERIFICATION] = {'store_id': str(customer.store_id), 'customer_id': str(customer.pk)}
    if not send_customer_otp(customer):
        messages.error(request, 'Kode belum dapat dikirim. Coba kirim ulang beberapa saat lagi.')
    return redirect('storefront:verify')


@sensitive_post_parameters('password1', 'password2')
@never_cache
@require_http_methods(['GET', 'POST'])
def customer_register_view(request):
    if pending_customer(request):
        return redirect('storefront:verify')

    form = CustomerRegisterForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            customer = register_customer(request.store, form.cleaned_data)
        except IntegrityError:
            customer = request.store.customers.filter(email=form.cleaned_data['email']).first()
            if customer is None:
                raise
            form.add_error('email', 'Email sudah dipakai di toko ini. Masuk untuk mengakses akun atau melanjutkan verifikasi.')
        else:
            return _start_verification(request, customer)

    return render(request, 'storefront/account_form.html', {'form': form, 'heading': 'Daftar pelanggan', 'mode': 'register'})


@sensitive_post_parameters('code')
@never_cache
@require_http_methods(['GET', 'POST'])
def customer_verify_view(request):
    customer = pending_customer(request)
    if customer is None:
        return redirect('storefront:login')

    action = request.POST.get('action')
    if action == 'restart':
        request.session.pop(CUSTOMER_VERIFICATION, None)
        return redirect('storefront:register')
    if action == 'resend':
        if not send_customer_otp(customer):
            messages.error(request, 'Kode belum dapat dikirim. Coba kirim ulang beberapa saat lagi.')
        return redirect('storefront:verify')

    form = VerifyEmailForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        if verify_customer_otp(customer, form.cleaned_data['code']):
            request.session.pop(CUSTOMER_VERIFICATION, None)
            messages.success(request, 'Email Anda berhasil diverifikasi. Silakan masuk.')
            return redirect('storefront:login')
        form.add_error('code', 'Kode salah, kedaluwarsa, atau batas percobaan habis.')
    return render(request, 'storefront/verify_email.html', {
        'form': form, 'customer': customer, 'otp': otp_status(customer),
    })


@sensitive_post_parameters('password')
@never_cache
@require_http_methods(['GET', 'POST'])
def customer_login_view(request):
    form = LoginForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        email = form.cleaned_data['email'].strip().lower()
        password = form.cleaned_data['password']
        user = authenticate(request, customer_email=email, password=password)
        if user is not None:
            login(request, user)
            request.session[CUSTOMER_STORE] = str(request.store.pk)
            if not form.cleaned_data['remember_me']:
                request.session.set_expiry(0)
            return redirect('storefront:home')

        customer = request.store.customers.select_related('user').filter(
            email=email, status='active', user__is_active=True, user__profile__email_verified_at__isnull=True,
        ).first()
        if customer is not None and customer.email == email and customer.user.check_password(password):
            return _start_verification(request, customer)
        form.add_error(None, 'Tidak dapat masuk dengan email dan password tersebut.')

    return render(request, 'storefront/account_form.html', {'form': form, 'heading': 'Masuk sebagai pelanggan', 'mode': 'login'})


@never_cache
@require_POST
def customer_logout_view(request):
    if request.session.get(CUSTOMER_STORE) == str(request.store.pk):
        logout(request)
    return redirect('storefront:login')

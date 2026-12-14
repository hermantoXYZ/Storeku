
from contextlib import nullcontext

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.files.storage import default_storage
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from app.forms import LoginForm, StoreRegisterForm, VerifyEmailForm
from app.models import Merchant, Store
from app.permissions import accessible_stores, can_verify_merchant_email
from app.services.authentication import register_store
from app.services.verification import (
    VERIFICATION_SESSION_KEY,
    confirm_merchant_email,
    get_otp_status,
    get_verification_user,
    send_merchant_verification,
    start_merchant_verification,
)


def _continue_email_verification(request, user, store=None):
    registration = request.session.get('registration_success', {})
    if store is None and registration.get('user_id') != user.pk:
        store = Store.objects.filter(
            merchant__user=user,
            merchant__status=Merchant.Status.PENDING,
            status=Store.Status.DRAFT,
        ).order_by('created_at').first()
        request.session.pop('registration_success', None)

    if store is not None:
        request.session['registration_success'] = {
            'user_id': user.pk,
            'name': store.name,
            'slug': store.slug,
            'email': user.email,
        }

    start_merchant_verification(request, user)
    return redirect('app:confirm_email')


@sensitive_post_parameters('password')
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def login_view(request):
    if accessible_stores(request.user).exists():
        return redirect(settings.LOGIN_REDIRECT_URL)

    form = LoginForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = authenticate(
            request,
            email=form.cleaned_data['email'],
            password=form.cleaned_data['password'],
        )

        if user is not None and accessible_stores(user).exists():
            login(request, user)
            request.session.set_expiry(settings.SESSION_COOKIE_AGE if form.cleaned_data['remember_me'] else 0)
            return redirect(settings.LOGIN_REDIRECT_URL)

        if user is not None and can_verify_merchant_email(user):
            return _continue_email_verification(request, user)

        form.add_error(None, 'Tidak dapat masuk dengan email dan password tersebut.')

    return render(request, 'authentication/login.html', {'form': form})


@never_cache
@require_POST
@csrf_protect
def logout_view(request):
    logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)


@sensitive_post_parameters('code', 'password')
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def confirm_email_view(request):
    registration = request.session.get('registration_success', {})
    challenge = request.session.get(VERIFICATION_SESSION_KEY)
    user = get_verification_user(challenge)
    action = request.POST.get('action') if request.method == 'POST' else None
    if user is None:
        request.session.pop(VERIFICATION_SESSION_KEY, None)
        if request.method == 'GET' and registration.get('verified'):
            return render(request, 'authentication/register_success.html', {'store_data': registration})

        if request.method == 'POST' and action != 'resume':
            return redirect('app:confirm_email')

        resume_form = LoginForm(request.POST if action == 'resume' else None)
        if action == 'resume' and resume_form.is_valid():
            user = authenticate(
                request,
                email=resume_form.cleaned_data['email'],
                password=resume_form.cleaned_data['password'],
            )
            if user is not None and can_verify_merchant_email(user):
                return _continue_email_verification(request, user)

            resume_form.add_error(None, 'Verifikasi tidak dapat dilanjutkan dengan email dan password tersebut.')

        return render(request, 'authentication/resume_verification.html', {'form': resume_form})

    if action == 'resend':
        result = send_merchant_verification(user, challenge)
        if result == 'failed':
            messages.error(request, 'Kode belum dapat dikirim. Coba lagi beberapa saat lagi.')
        return redirect('app:confirm_email')

    is_registration = registration.get('user_id') == user.pk
    form = VerifyEmailForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST':
        if form.is_valid():
            if confirm_merchant_email(challenge, form.cleaned_data['code']):
                request.session.pop(VERIFICATION_SESSION_KEY, None)
                if is_registration:
                    registration['verified'] = True
                    request.session['registration_success'] = registration
                    return redirect('app:confirm_email')

                messages.success(request, 'Email berhasil diverifikasi. Silakan masuk.')
                return redirect('app:login')

            form.add_error('code', 'Kode salah, kedaluwarsa, atau batas percobaan tercapai. Anda dapat meminta kode baru.')

        form.data = {}

    context = {
        'form': form,
        'verification_user': user,
        'is_registration': is_registration,
        'otp': get_otp_status(challenge),
    }
    return render(request, 'authentication/verify_email.html', context)


@sensitive_post_parameters('password1', 'password2')
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def register_view(request):
    registration = request.session.get('registration_success', {})
    challenge = request.session.get(VERIFICATION_SESSION_KEY)
    if (
        isinstance(challenge, dict)
        and registration.get('user_id') == challenge.get('user_id')
        and not registration.get('verified')
        and get_verification_user(challenge) is not None
    ):
        return redirect('app:confirm_email')

    previous = request.session.get('store_registration', {})
    if request.method == 'POST':
        form = StoreRegisterForm(request.POST, request.FILES)
        if form.is_valid():
            logo = form.cleaned_data['logo']
            legacy_logo_path = previous.get('logo_path')
            try:
                # Existing registration sessions may have a previously uploaded logo.
                logo_context = default_storage.open(legacy_logo_path, 'rb') if legacy_logo_path and not logo else nullcontext(logo)
                with logo_context as upload:
                    store = register_store(
                        data=form.cleaned_data,
                        password=form.cleaned_data['password1'],
                        logo=upload,
                    )
            except ValidationError as error:
                if getattr(error, 'code', None) == 'email_in_use':
                    form.add_error('email', error)
                else:
                    form.add_error(None, ' '.join(error.messages))
            except IntegrityError:
                form.add_error(None, 'Registrasi gagal. Periksa kembali email dan subdomain.')
            except OSError:
                form.add_error('logo', 'Logo tidak dapat diproses. Silakan unggah ulang.')
            else:
                request.session.pop('store_registration', None)
                if legacy_logo_path:
                    try:
                        default_storage.delete(legacy_logo_path)
                    except OSError:
                        pass

                return _continue_email_verification(request, store.owner, store)

        if form.has_error('email', 'email_in_use') and form['password1'].value():
            user = authenticate(request, email=form['email'].value(), password=form['password1'].value())
            if user is not None and can_verify_merchant_email(user):
                messages.info(request, 'Lanjutkan verifikasi untuk akun yang sudah dibuat.')
                return _continue_email_verification(request, user)
    else:
        form = StoreRegisterForm(initial=previous)

    return render(request, 'authentication/register.html', {'form': form})

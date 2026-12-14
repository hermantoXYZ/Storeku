import logging
import secrets
from time import time
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

from app.models import Customer, UserProfile


logger = logging.getLogger(__name__)
CUSTOMER_VERIFICATION = 'customer_email_verification'
CUSTOMER_STORE = 'customer_store'


@transaction.atomic
@sensitive_variables('data')
def register_customer(store, data):
    user = get_user_model().objects.create_user(
        username=uuid4().hex,
        password=data['password1'],
        first_name=data['first_name'],
        last_name=data['last_name'],
    )
    UserProfile.objects.create(user=user, phone=data['phone'])
    return store.customers.create(user=user, email=data['email'])


def pending_customer(request):
    pending = request.session.get(CUSTOMER_VERIFICATION, {})
    if pending.get('store_id') != str(request.store.pk):
        return None
    return request.store.customers.select_related('user').filter(
        pk=pending['customer_id'],
        status='active',
        user__is_active=True,
        user__profile__email_verified_at__isnull=True,
    ).first()


def _otp_key(customer):
    return f'customer-email-otp:{customer.store_id}:{customer.pk}'


@sensitive_variables('code')
def _otp_digest(customer, generation, code):
    value = f'{customer.store_id}:{customer.pk}:{customer.email}:{customer.user.password}:{generation}:{code}'
    return salted_hmac('app.customer-email-otp', value, algorithm='sha256').hexdigest()


def otp_status(customer):
    key = _otp_key(customer)
    return {
        'code_sent': cache.get(key) is not None,
        'resend_in': max(0, cache.get(f'{key}:resend', 0) - int(time())),
    }


@sensitive_variables('code')
def send_customer_otp(customer):
    key = _otp_key(customer)
    cooldown = settings.EMAIL_OTP_RESEND_SECONDS
    if not cache.add(f'{key}:resend', int(time()) + cooldown, timeout=cooldown):
        return True

    code = f'{secrets.randbelow(1_000_000):06d}'
    generation = uuid4().hex
    age = settings.EMAIL_OTP_MAX_AGE
    try:
        sent = send_mail(
            'Kode verifikasi akun pelanggan',
            f'Kode verifikasi akun Anda di {customer.store.name}: {code}\nKode berlaku {age // 60} menit.',
            settings.DEFAULT_FROM_EMAIL,
            [customer.email],
        )
    except OSError:
        sent = 0

    if not sent:
        logger.warning('Kode verifikasi pelanggan gagal dikirim.')
        return False

    cache.set(f'{key}:{generation}:attempts', 0, timeout=age)
    cache.set(key, (generation, _otp_digest(customer, generation, code)), timeout=age)
    return True


@transaction.atomic
@sensitive_variables('code')
def verify_customer_otp(customer, code):
    key = _otp_key(customer)
    state = cache.get(key)
    if state is None:
        return False

    generation, expected = state
    try:
        attempts = cache.incr(f'{key}:{generation}:attempts')
    except ValueError:
        return False

    if attempts > settings.EMAIL_OTP_MAX_ATTEMPTS or not constant_time_compare(expected, _otp_digest(customer, generation, code)):
        return False

    if cache.get(key) != state:
        return False

    updated = UserProfile.objects.filter(user=customer.user, email_verified_at__isnull=True).update(
        email_verified_at=timezone.now(),
        updated_at=timezone.now(),
    )
    if updated:
        transaction.on_commit(lambda: cache.delete(key))
    return bool(updated)

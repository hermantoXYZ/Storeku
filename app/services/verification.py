import logging
import secrets
from time import time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

from app.models import Merchant, UserProfile
from app.permissions import can_verify_merchant_email


User = get_user_model()
logger = logging.getLogger(__name__)
VERIFICATION_SESSION_KEY = 'merchant_email_verification'


def _binding(user, nonce):
    value = f'{user.pk}:{user.email}:{user.password}:{nonce}'
    return salted_hmac('app.merchant-email-session', value, algorithm='sha256').hexdigest()


@sensitive_variables('code')
def _otp_digest(binding, generation, code):
    return salted_hmac('app.merchant-email-otp', f'{binding}:{generation}:{code}', algorithm='sha256').hexdigest()


def start_merchant_verification(request, user):
    challenge = request.session.get(VERIFICATION_SESSION_KEY)
    if isinstance(challenge, dict) and challenge['user_id'] == user.pk:
        if constant_time_compare(challenge['binding'], _binding(user, challenge['nonce'])):
            return

    nonce = secrets.token_urlsafe(32)
    challenge = {'user_id': user.pk, 'nonce': nonce, 'binding': _binding(user, nonce)}
    request.session.cycle_key()
    request.session[VERIFICATION_SESSION_KEY] = challenge
    transaction.on_commit(lambda: send_merchant_verification(user, challenge))


def get_verification_user(challenge, *, lock=False):
    if not isinstance(challenge, dict):
        return None

    users = User.objects.select_for_update() if lock else User.objects.all()
    user = users.filter(pk=challenge['user_id']).first()
    if user is not None and constant_time_compare(challenge['binding'], _binding(user, challenge['nonce'])):
        if can_verify_merchant_email(user):
            return user

    return None


def get_otp_status(challenge):
    user_id = challenge['user_id']
    state = cache.get(f'merchant-email-otp:code:{user_id}')
    cooldown_until = cache.get(f'merchant-email-otp:send:{user_id}', 0)
    return {
        'code_sent': state is not None and state['nonce'] == challenge['nonce'],
        'resend_in': max(0, cooldown_until - int(time())),
    }


@sensitive_variables('code')
def send_merchant_verification(user, challenge):
    cooldown = settings.EMAIL_OTP_RESEND_SECONDS
    if not cache.add(f'merchant-email-otp:send:{user.pk}', int(time()) + cooldown, timeout=cooldown):
        return 'cooldown'

    code = f'{secrets.randbelow(1_000_000):06d}'
    generation = secrets.token_urlsafe(16)
    context = {'code': code, 'valid_minutes': settings.EMAIL_OTP_MAX_AGE // 60}
    try:
        sent = send_mail(
            'Kode verifikasi email Storeku.id',
            render_to_string('emails/verify_email.txt', context),
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            html_message=render_to_string('emails/verify_email.html', context),
        )
    except OSError:
        sent = 0

    if not sent:
        logger.warning('Kode verifikasi email portal merchant gagal dikirim.')
        return 'failed'

    age = settings.EMAIL_OTP_MAX_AGE
    cache.set(f'merchant-email-otp:attempts:{generation}', 0, timeout=age)
    cache.set(f'merchant-email-otp:code:{user.pk}', {
        'nonce': challenge['nonce'],
        'generation': generation,
        'digest': _otp_digest(challenge['binding'], generation, code),
    }, timeout=age)
    return 'sent'


@sensitive_variables('code')
@transaction.atomic
def confirm_merchant_email(challenge, code):
    user = get_verification_user(challenge, lock=True)
    if user is None:
        return False

    state = cache.get(f'merchant-email-otp:code:{user.pk}')
    if state is None or state['nonce'] != challenge['nonce']:
        return False

    generation = state['generation']
    try:
        attempts = cache.incr(f'merchant-email-otp:attempts:{generation}')
    except ValueError:
        return False

    if attempts > settings.EMAIL_OTP_MAX_ATTEMPTS or not constant_time_compare(
        state['digest'], _otp_digest(challenge['binding'], generation, code),
    ):
        return False

    now = timezone.now()
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.email_verified_at = now
    profile.save(update_fields=['email_verified_at', 'updated_at'])
    Merchant.objects.filter(user=user, status=Merchant.Status.PENDING).update(
        status=Merchant.Status.ACTIVE,
        activated_at=now,
        updated_at=now,
    )
    return True

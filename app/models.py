
import os
import uuid
import hashlib
import secrets

from datetime import timedelta

from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import RegexValidator
from django.core.exceptions import ValidationError


# ==================================================
# VALIDATORS
# ==================================================

phone_validator = RegexValidator(
    regex=r'^\+?[0-9]{8,15}$',
    message='Nomor telepon tidak valid.'
)

subdomain_validator = RegexValidator(
    regex=r'^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$',
    message='Gunakan huruf kecil, angka, dan tanda hubung.'
)


# ==================================================
# UTILITIES
# ==================================================

def rename_profile_photo(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return os.path.join('users', 'profile', f'{uuid.uuid4().hex}{ext}')


def rename_store_logo(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return os.path.join('stores', str(instance.id), 'logo', f'{uuid.uuid4().hex}{ext}')


def invitation_expiry():
    return timezone.now() + timedelta(days=7)


# ==================================================
# STORE ROLE
# ==================================================

class StoreRole(models.TextChoices):
    ADMIN = 'admin', 'Store Admin'
    FINANCE = 'finance', 'Finance'
    CUSTOMER_SUPPORT = 'customer_support', 'Customer Support'
    WAREHOUSE = 'warehouse', 'Warehouse Staff'


# ==================================================
# USER PROFILE
# ==================================================

class UserProfile(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name='profile')
    phone = models.CharField(max_length=25, validators=[phone_validator], blank=True)
    photo = models.ImageField(upload_to=rename_profile_photo, blank=True, null=True)
    country = models.CharField(max_length=100, default='Indonesia')
    email_verified_at = models.DateTimeField(blank=True, null=True)
    phone_verified_at = models.DateTimeField(blank=True, null=True)
    terms_accepted_at = models.DateTimeField(blank=True, null=True)
    terms_version = models.CharField(max_length=30, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'User Profile'
        verbose_name_plural = 'User Profiles'

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def email(self):
        return self.user.email

    @property
    def is_email_verified(self):
        return self.email_verified_at is not None

    @property
    def is_phone_verified(self):
        return self.phone_verified_at is not None

    def __str__(self):
        return self.full_name


# ==================================================
# MERCHANT
# ==================================================

class Merchant(models.Model):

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        ACTIVE = 'active', 'Active'
        INACTIVE = 'inactive', 'Inactive'
        SUSPENDED = 'suspended', 'Suspended'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='merchant')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    onboarding_completed = models.BooleanField(default=False)
    activated_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Merchant'
        verbose_name_plural = 'Merchants'
        ordering = ['-created_at']

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def email(self):
        return self.user.email

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE and self.user.is_active

    def __str__(self):
        return self.full_name


# ==================================================
# STORE
# ==================================================

class Store(models.Model):

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        ACTIVE = 'active', 'Active'
        INACTIVE = 'inactive', 'Inactive'
        SUSPENDED = 'suspended', 'Suspended'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name='stores')
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=63, unique=True, validators=[subdomain_validator])
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to=rename_store_logo, blank=True, null=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=25, validators=[phone_validator], blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Store'
        verbose_name_plural = 'Stores'
        ordering = ['-created_at']

    def clean(self):
        super().clean()

        reserved_slugs = [
            'www', 'admin', 'app', 'api', 'mail',
            'dashboard', 'static', 'media', 'support',
            'cdn', 'login', 'register', 'billing',
            'account', 'help', 'smtp', 'auth', 'status',
            'docs', 'assets', 'payment', 'checkout',
        ]

        if self.slug and self.slug.lower() in reserved_slugs:
            raise ValidationError({
                'slug': 'Subdomain ini tidak dapat digunakan.'
            })

    @property
    def subdomain(self):
        return f'{self.slug}.storeku.id'

    @property
    def store_url(self):
        return f'https://{self.subdomain}'

    @property
    def owner(self):
        return self.merchant.user

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE and self.merchant.is_active

    def __str__(self):
        return self.name


# ==================================================
# STORE MEMBER
# ==================================================

class StoreMember(models.Model):

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        INACTIVE = 'inactive', 'Inactive'
        SUSPENDED = 'suspended', 'Suspended'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='store_memberships')
    role = models.CharField(max_length=30, choices=StoreRole.choices)
    display_name = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='invited_store_members', blank=True, null=True)
    joined_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Store Member'
        verbose_name_plural = 'Store Members'
        ordering = ['-joined_at']
        constraints = [
            models.UniqueConstraint(fields=['store', 'user'], name='unique_store_member')
        ]

    def clean(self):
        super().clean()

        if self.store_id and self.user_id:
            if self.store.merchant.user_id == self.user_id:
                raise ValidationError({
                    'user': 'Pemilik toko tidak perlu didaftarkan sebagai anggota tim.'
                })

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def email(self):
        return self.user.email

    @property
    def name(self):
        return self.display_name or self.user.email or self.user.username

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE and self.user.is_active

    def __str__(self):
        return f'{self.name} - {self.store.name} ({self.get_role_display()})'


# ==================================================
# STORE INVITATION
# ==================================================

class StoreInvitation(models.Model):

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        ACCEPTED = 'accepted', 'Accepted'
        REVOKED = 'revoked', 'Revoked'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='invitations')
    email = models.EmailField()
    display_name = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=30, choices=StoreRole.choices)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='sent_store_invitations', blank=True, null=True)
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='accepted_store_invitations', blank=True, null=True)
    expires_at = models.DateTimeField(default=invitation_expiry)
    accepted_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Store Invitation'
        verbose_name_plural = 'Store Invitations'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['store', 'email', 'status'])
        ]

    @staticmethod
    def hash_token(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def generate_token(self):
        token = secrets.token_urlsafe(32)
        self.token_hash = self.hash_token(token)
        return token

    def verify_token(self, token):
        if not token or not self.token_hash:
            return False

        return secrets.compare_digest(
            self.token_hash,
            self.hash_token(token)
        )

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    @property
    def is_valid(self):
        return self.status == self.Status.PENDING and not self.is_expired

    def __str__(self):
        return f'{self.email} - {self.store.name}'


# ==================================================
# CUSTOMER
# ==================================================

class Customer(models.Model):

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        INACTIVE = 'inactive', 'Inactive'
        BLOCKED = 'blocked', 'Blocked'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='customer_profiles')
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name='customers')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    marketing_consent = models.BooleanField(default=False)
    marketing_consent_at = models.DateTimeField(blank=True, null=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Customer'
        verbose_name_plural = 'Customers'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'store'], name='unique_customer_per_store')
        ]

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def email(self):
        return self.user.email

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE and self.user.is_active

    def __str__(self):
        return f'{self.full_name} - {self.store.name}'


import os
import uuid
import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import models
from django.db.models.functions import Lower, SHA256, Trim
from django.db.models.lookups import Exact
from django.conf import settings
from django.utils import timezone
from django.core.validators import MinValueValidator, RegexValidator
from django.core.exceptions import ValidationError

phone_validator = RegexValidator(
    regex=r'^\+?[0-9]{8,15}$',
    message='Nomor telepon tidak valid.'
)

subdomain_validator = RegexValidator(
    regex=r'^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$',
    message='Gunakan huruf kecil, angka, dan tanda hubung.'
)

def rename_profile_photo(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return os.path.join('users', 'profile', f'{uuid.uuid4().hex}{ext}')


def rename_store_logo(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return os.path.join('stores', str(instance.id), 'logo', f'{uuid.uuid4().hex}{ext}')


def rename_product_image(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return os.path.join('stores', str(instance.product.store_id), 'products', str(instance.product_id), f'{uuid.uuid4().hex}{ext}')


def invitation_expiry():
    return timezone.now() + timedelta(days=7)

ROLE_CHOICES = [
    ('admin', 'Store Admin'),
    ('finance', 'Finance'),
    ('customer_support', 'Customer Support'),
    ('warehouse', 'Warehouse Staff'),
]

class UserProfile(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name='profile')
    phone = models.CharField(max_length=25, validators=[phone_validator], blank=True)
    photo = models.ImageField(upload_to=rename_profile_photo, blank=True, null=True)
    email_verified_at = models.DateTimeField(blank=True, null=True)
    phone_verified_at = models.DateTimeField(blank=True, null=True)
    terms_accepted_at = models.DateTimeField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'User Profile'
        verbose_name_plural = 'User Profiles'

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def is_email_verified(self):
        return self.email_verified_at is not None

    @property
    def is_phone_verified(self):
        return self.phone_verified_at is not None

    def __str__(self):
        return self.full_name


class Merchant(models.Model):

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('suspended', 'Suspended'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='merchant')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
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
    def is_active(self):
        return self.status == 'active' and self.user.is_active

    def __str__(self):
        return self.full_name

class Store(models.Model):

    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('suspended', 'Suspended'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name='stores')
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=63, unique=True, validators=[subdomain_validator])
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to=rename_store_logo, blank=True, null=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=25, validators=[phone_validator], blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Store'
        verbose_name_plural = 'Stores'
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['merchant'], name='unique_store_per_merchant')]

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
        return self.status == 'active' and self.merchant.is_active

    def __str__(self):
        return self.name


# ==================================================
# PRODUCT
# ==================================================

class ProductCategory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='product_categories')
    name = models.CharField('Nama kategori', max_length=100)

    class Meta:
        ordering = ['name', 'pk']
        constraints = [models.UniqueConstraint(Lower('name'), 'store', name='unique_product_category_name_per_store')]

    def __str__(self):
        return self.name


class ProductTag(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='product_tags')
    name = models.CharField('Nama tag', max_length=100)

    class Meta:
        ordering = ['name', 'pk']
        constraints = [models.UniqueConstraint(Lower('name'), 'store', name='unique_product_tag_name_per_store')]

    def __str__(self):
        return self.name


class Product(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draf'),
        ('active', 'Aktif'),
        ('inactive', 'Nonaktif'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='products')
    kategori = models.ForeignKey(ProductCategory, on_delete=models.SET_NULL, related_name='products', verbose_name='Kategori', blank=True, null=True)
    tags = models.ManyToManyField(ProductTag, related_name='products', verbose_name='Tag', blank=True)
    nama_product = models.CharField('Nama produk', max_length=150)
    ringkasan_singkat = models.CharField('Ringkasan singkat', max_length=255, blank=True)
    deskripsi = models.TextField('Deskripsi', blank=True)
    harga = models.DecimalField('Harga', max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    harga_sale = models.DecimalField('Harga sale', max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], blank=True, null=True)
    berakhir_pada = models.DateTimeField('Harga sale berakhir pada', blank=True, null=True)
    status_product = models.CharField('Status produk', max_length=20, choices=STATUS_CHOICES, default='draft')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'pk']

    def clean(self):
        super().clean()
        if self.kategori_id and not ProductCategory.objects.filter(pk=self.kategori_id, store_id=self.store_id).exists():
            raise ValidationError({'kategori': 'Pilih kategori dari toko ini.'})
        if self.harga_sale is None and self.berakhir_pada is not None:
            raise ValidationError({'berakhir_pada': 'Isi harga sale sebelum menentukan waktu berakhir.'})
        if self.harga_sale is not None and self.harga is not None and self.harga_sale >= self.harga:
            raise ValidationError({'harga_sale': 'Harga sale harus lebih rendah dari harga normal.'})

    @property
    def harga_saat_ini(self):
        if self.harga_sale is not None and (self.berakhir_pada is None or self.berakhir_pada > timezone.now()):
            return self.harga_sale
        return self.harga

    def __str__(self):
        return self.nama_product


class ProductImage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='images')
    gambar = models.ImageField('Gambar', upload_to=rename_product_image, max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']

    def __str__(self):
        return f'Gambar {self.product.nama_product}'


# ==================================================
# STORE MEMBER
# ==================================================

class StoreMember(models.Model):

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('suspended', 'Suspended'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='store_memberships')
    role = models.CharField(max_length=30, choices=ROLE_CHOICES)
    display_name = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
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
    def name(self):
        return self.display_name or self.user.email or self.user.username

    @property
    def is_active(self):
        return self.status == 'active' and self.user.is_active

    def __str__(self):
        return f'{self.name} - {self.store.name} ({self.get_role_display()})'


# ==================================================
# STORE INVITATION
# ==================================================

class StoreInvitation(models.Model):

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('revoked', 'Revoked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='invitations')
    email = models.EmailField()
    display_name = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=30, choices=ROLE_CHOICES)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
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
        return self.status == 'pending' and not self.is_expired

    def __str__(self):
        return f'{self.email} - {self.store.name}'

# ==================================================
# CUSTOMER
# ==================================================

class Customer(models.Model):

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('blocked', 'Blocked'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='customer')
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name='customers')
    email = models.EmailField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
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
            models.UniqueConstraint(fields=['store', 'email'], name='unique_customer_email_per_store'),
            models.CheckConstraint(condition=~models.Q(email=''), name='customer_has_email'),
            models.CheckConstraint(condition=Exact(SHA256('email'), SHA256(Lower(Trim('email')))), name='customer_email_is_normalized'),
        ]

    def clean_fields(self, exclude=None):
        if self.email:
            self.email = self.email.strip().lower()
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def full_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def is_active(self):
        return self.status == 'active' and self.user.is_active

    def __str__(self):
        return f'{self.full_name} - {self.store.name}'

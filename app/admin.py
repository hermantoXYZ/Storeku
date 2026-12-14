
from django import forms
from django.contrib import admin
from django.db import transaction
from .models import UserProfile, Merchant, Store, StoreMember, StoreInvitation


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'user__email', 'phone', 'is_email_verified')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__email', 'phone')
    readonly_fields = ('uuid', 'email_verified_at', 'phone_verified_at')
    list_select_related = ('user',)
    list_per_page = 25

@admin.register(Merchant)
class MerchantAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'user__email', 'status', 'activated_at', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__email')
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_select_related = ('user',)
    ordering = ('-created_at',)
    list_per_page = 25

class StoreAdminForm(forms.ModelForm):
    def clean_merchant(self):
        merchant = self.cleaned_data['merchant']
        if merchant.pk == self.instance.merchant_id:
            return merchant

        # The admin change form holds this transaction until the store is saved.
        if transaction.get_connection().in_atomic_block:
            merchant = Merchant.objects.select_for_update().get(pk=merchant.pk)

        if merchant.stores.exists():
            raise forms.ValidationError('Merchant ini sudah memiliki satu toko.')

        return merchant


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    form = StoreAdminForm
    list_display = ('name', 'merchant', 'subdomain', 'status', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('name', 'slug', 'email', 'merchant__user__username', 'merchant__user__email')
    readonly_fields = ('id', 'subdomain', 'store_url', 'created_at', 'updated_at')
    list_select_related = ('merchant__user',)
    prepopulated_fields = {'slug': ('name',)}
    ordering = ('-created_at',)
    list_per_page = 25


@admin.register(StoreMember)
class StoreMemberAdmin(admin.ModelAdmin):
    list_display = ('name', 'user__email', 'store', 'role', 'status', 'joined_at')
    list_filter = ('role', 'status', 'store', 'joined_at')
    search_fields = ('display_name', 'user__username', 'user__first_name', 'user__last_name', 'user__email', 'store__name')
    readonly_fields = ('id', 'joined_at', 'updated_at')
    list_select_related = ('user', 'store')
    ordering = ('-joined_at',)
    list_per_page = 25


@admin.register(StoreInvitation)
class StoreInvitationAdmin(admin.ModelAdmin):
    list_display = ('email', 'display_name', 'store', 'role', 'status', 'expires_at', 'is_expired')
    list_filter = ('role', 'status', 'store', 'created_at')
    search_fields = ('email', 'display_name', 'store__name')
    readonly_fields = ('id', 'store', 'email', 'display_name', 'role', 'status', 'invited_by', 'accepted_by', 'expires_at', 'accepted_at', 'created_at', 'updated_at')
    exclude = ('token_hash',)
    list_select_related = ('store', 'invited_by', 'accepted_by')
    ordering = ('-created_at',)
    list_per_page = 25

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

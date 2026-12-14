import re
from io import BytesIO
from smtplib import SMTPException
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from PIL import Image

from app.models import Customer, Merchant, Store, StoreInvitation, StoreMember, StoreRole, UserProfile
from app.permissions import accessible_stores


class MerchantAuthenticationTests(TestCase):
    password = 'Contoh-UntukTes!98472'
    login_error = 'Tidak dapat masuk dengan email dan password tersebut.'

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user('owner', 'owner@example.test', cls.password, first_name='Pemilik')
        cls.operator = User.objects.create_user('operator', 'operator@example.test', cls.password)
        UserProfile.objects.create(user=cls.owner, email_verified_at=timezone.now())
        UserProfile.objects.create(user=cls.operator, email_verified_at=timezone.now())
        cls.merchant = Merchant.objects.create(user=cls.owner, status=Merchant.Status.ACTIVE)
        cls.store = Store.objects.create(merchant=cls.merchant, name='Toko Utama', slug='toko-utama', status=Store.Status.ACTIVE)
        cls.membership = StoreMember.objects.create(store=cls.store, user=cls.operator, role=StoreRole.ADMIN)

    def setUp(self):
        self.login_url = reverse('app:login')
        self.logout_url = reverse('app:logout')
        self.dashboard_url = reverse('app:merchant_dashboard')

    def submit_login(self, email, password=None, **fields):
        return self.client.post(self.login_url, {
            'email': email,
            'password': self.password if password is None else password,
            **fields,
        })

    def assert_login_denied(self, response):
        self.assertContains(response, self.login_error)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_merchant_login_normalizes_email_and_redirects_to_dashboard(self):
        self.assertRedirects(self.submit_login('  OWNER@EXAMPLE.TEST  '), self.dashboard_url)
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, 'Pemilik')
        self.assertContains(response, self.owner.email)
        self.assertContains(response, self.store.name)
        self.assertContains(response, 'Aktif')
        self.assertRedirects(self.client.get(self.login_url), self.dashboard_url)

    def test_dashboard_revalidates_email_verification_after_login(self):
        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        UserProfile.objects.filter(user=self.owner).update(email_verified_at=None)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
        self.client.post(self.logout_url)
        self.assertRedirects(self.submit_login(self.owner.email), reverse('app:confirm_email'))
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_each_operator_role_can_sign_in(self):
        for role in StoreRole.values:
            with self.subTest(role=role):
                StoreMember.objects.filter(pk=self.membership.pk).update(role=role)
                self.assertRedirects(self.submit_login(self.operator.email), self.dashboard_url)
                self.assertContains(self.client.get(self.dashboard_url), self.store.name)
                self.client.post(self.logout_url)

    def test_wrong_password_and_unknown_email_use_the_same_error(self):
        self.assert_login_denied(self.submit_login(self.owner.email, password='incorrect'))
        self.assert_login_denied(self.submit_login('unknown@example.test'))

    def test_duplicate_email_is_rejected_even_when_only_one_account_is_active(self):
        get_user_model().objects.create_user('other-owner', 'OWNER@example.test', self.password, is_active=False)
        self.assert_login_denied(self.submit_login(self.owner.email))

    def test_merchant_login_does_not_use_username_fallback(self):
        get_user_model().objects.filter(pk=self.owner.pk).update(username='username@example.test')
        self.assert_login_denied(self.submit_login('username@example.test'))

    def test_inactive_user_cannot_sign_in(self):
        get_user_model().objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assert_login_denied(self.submit_login(self.owner.email))
        self.assert_login_denied(self.submit_login(self.operator.email))

    def test_inactive_or_suspended_merchant_denies_owner_and_operator(self):
        for status in (Merchant.Status.INACTIVE, Merchant.Status.SUSPENDED):
            with self.subTest(status=status):
                Merchant.objects.filter(pk=self.merchant.pk).update(status=status)
                self.assert_login_denied(self.submit_login(self.owner.email))
                self.assert_login_denied(self.submit_login(self.operator.email))

    def test_inactive_suspended_or_invalid_membership_denies_operator(self):
        for status in (StoreMember.Status.INACTIVE, StoreMember.Status.SUSPENDED):
            with self.subTest(status=status):
                StoreMember.objects.filter(pk=self.membership.pk).update(status=status)
                self.assert_login_denied(self.submit_login(self.operator.email))

        StoreMember.objects.filter(pk=self.membership.pk).update(status=StoreMember.Status.ACTIVE, role='invalid')
        self.assert_login_denied(self.submit_login(self.operator.email))

    def test_inactive_and_suspended_stores_deny_owner_and_operator(self):
        for status in (Store.Status.INACTIVE, Store.Status.SUSPENDED):
            with self.subTest(status=status):
                Store.objects.filter(pk=self.store.pk).update(status=status)
                self.assert_login_denied(self.submit_login(self.owner.email))
                self.assert_login_denied(self.submit_login(self.operator.email))

    def test_active_owner_can_see_a_draft_store_but_operator_cannot(self):
        Store.objects.filter(pk=self.store.pk).update(status=Store.Status.DRAFT)
        self.assert_login_denied(self.submit_login(self.operator.email))
        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        self.assertContains(self.client.get(self.dashboard_url), self.store.name)

    @override_settings(DEBUG=True, ALLOW_PENDING_MERCHANT_ONBOARDING=True)
    def test_pending_merchant_only_sees_owned_draft_in_development(self):
        Merchant.objects.filter(pk=self.merchant.pk).update(status=Merchant.Status.PENDING)
        draft = Store.objects.create(merchant=self.merchant, name='Toko Draf', slug='toko-draf')
        StoreMember.objects.create(store=draft, user=self.operator, role=StoreRole.ADMIN)
        self.assert_login_denied(self.submit_login(self.operator.email))
        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, 'Toko Draf')
        self.assertContains(response, 'hanya tersedia untuk onboarding')
        self.assertNotContains(response, self.store.name)
        draft.refresh_from_db()
        self.merchant.refresh_from_db()
        self.assertEqual(draft.status, Store.Status.DRAFT)
        self.assertEqual(self.merchant.status, Merchant.Status.PENDING)

    def test_pending_merchant_cannot_sign_in_when_onboarding_exception_disabled(self):
        Merchant.objects.filter(pk=self.merchant.pk).update(status=Merchant.Status.PENDING)
        Store.objects.filter(pk=self.store.pk).update(status=Store.Status.DRAFT)
        with override_settings(DEBUG=True, ALLOW_PENDING_MERCHANT_ONBOARDING=False):
            self.assert_login_denied(self.submit_login(self.owner.email))
        with override_settings(DEBUG=False, ALLOW_PENDING_MERCHANT_ONBOARDING=True):
            self.assert_login_denied(self.submit_login(self.owner.email))

    def test_customer_only_cannot_sign_in_or_open_dashboard(self):
        customer = get_user_model().objects.create_user('customer', 'customer@example.test', self.password)
        Customer.objects.create(user=customer, store=self.store)
        self.assert_login_denied(self.submit_login(customer.email))
        self.client.force_login(customer)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)

    def test_platform_superuser_keeps_username_login_without_merchant_access(self):
        admin = get_user_model().objects.create_superuser('platform-admin', 'platform@example.test', self.password)
        self.assert_login_denied(self.submit_login(admin.email))

        admin_login_url = reverse('admin:login')
        admin_index_url = reverse('admin:index')
        response = self.client.get(admin_login_url)
        self.assertEqual(response.context['next'], admin_index_url)
        self.client.post(admin_login_url, {'username': admin.email, 'password': self.password})
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertRedirects(
            self.client.post(admin_login_url, {
                'username': admin.username,
                'password': self.password,
                'next': response.context['next'],
            }),
            admin_index_url,
        )
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
        admin_page = self.client.get(admin_index_url)
        self.assertContains(admin_page, '/static/administration/admin.css')
        self.assertContains(admin_page, 'Admin platform')

    def test_anonymous_dashboard_access_redirects_to_login(self):
        self.assertRedirects(self.client.get(self.dashboard_url), f'{self.login_url}?next={self.dashboard_url}')

    def test_dashboard_only_lists_owned_and_valid_member_stores(self):
        User = get_user_model()
        other_owner = User.objects.create_user('other', 'other@example.test')
        other_merchant = Merchant.objects.create(user=other_owner, status=Merchant.Status.ACTIVE)
        operator_store = Store.objects.create(merchant=other_merchant, name='Toko Tim', slug='toko-tim', status=Store.Status.ACTIVE)
        foreign_store = Store.objects.create(merchant=other_merchant, name='Toko Rahasia', slug='toko-rahasia', status=Store.Status.ACTIVE)
        draft = Store.objects.create(merchant=self.merchant, name='Draf Kedua', slug='draf-kedua')
        StoreMember.objects.create(store=operator_store, user=self.owner, role=StoreRole.FINANCE)
        StoreMember.objects.create(store=foreign_store, user=self.owner, role=StoreRole.ADMIN, status=StoreMember.Status.SUSPENDED)
        StoreMember.objects.create(store=foreign_store, user=self.operator, role=StoreRole.ADMIN)
        Customer.objects.create(store=foreign_store, user=self.owner)

        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        response = self.client.get(self.dashboard_url, {'store': foreign_store.pk, 'role': StoreRole.ADMIN})
        self.assertContains(response, self.store.name)
        self.assertContains(response, operator_store.name)
        self.assertContains(response, draft.name)
        self.assertNotContains(response, foreign_store.name)
        self.assertFalse(accessible_stores(self.owner).filter(pk=foreign_store.pk).exists())

    def test_revoked_membership_is_revalidated_after_login(self):
        self.assertRedirects(self.submit_login(self.operator.email), self.dashboard_url)
        StoreMember.objects.filter(pk=self.membership.pk).update(status=StoreMember.Status.SUSPENDED)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
        self.assertEqual(self.client.get(self.login_url).status_code, 200)

    def test_store_switcher_displays_only_the_selected_stores_data(self):
        User = get_user_model()
        first = User.objects.create_user('first-customer', 'first-store@example.test')
        second = User.objects.create_user('second-customer', 'second-store@example.test')
        other_store = Store.objects.create(merchant=self.merchant, name='Toko Kedua', slug='toko-kedua')
        Customer.objects.create(user=first, store=self.store)
        Customer.objects.create(user=second, store=other_store)
        self.client.force_login(self.owner)

        page = self.client.get(reverse('app:store_dashboard', args=[other_store.slug]))
        self.assertEqual(page.context['store'], other_store)
        self.assertContains(page, second.email)
        self.assertNotContains(page, first.email)
        self.assertContains(page, reverse('app:store_dashboard', args=[self.store.slug]))
        self.assertEqual(page.context['metrics'][0]['value'], 1)

    def test_store_dashboard_sections_require_the_expected_role(self):
        customer = get_user_model().objects.create_user('private-customer', 'private-customer@example.test')
        Customer.objects.create(user=customer, store=self.store)
        invitation = StoreInvitation(store=self.store, email='invite@example.test', role=StoreRole.FINANCE)
        invitation.generate_token()
        invitation.save()
        urls = {name: reverse(f'app:dashboard_{name}', args=[self.store.slug]) for name in ('settings', 'customers')}
        self.client.force_login(self.operator)

        for role in StoreRole.values:
            with self.subTest(role=role):
                StoreMember.objects.filter(pk=self.membership.pk).update(role=role)
                page = self.client.get(self.dashboard_url)
                self.assertContains(page, StoreRole(role).label)
                can_view_customers = role in (StoreRole.ADMIN, StoreRole.CUSTOMER_SUPPORT)
                self.assertEqual(customer.email in page.content.decode(), can_view_customers)
                self.assertEqual(self.client.get(urls['customers']).status_code, 200 if can_view_customers else 403)
                self.assertEqual(self.client.get(urls['settings']).status_code, 200 if role == StoreRole.ADMIN else 403)
                if role == StoreRole.ADMIN:
                    metrics = {metric['label']: metric['value'] for metric in page.context['metrics']}
                    self.assertEqual(metrics, {'Pelanggan': 1, 'Pelanggan aktif': 1, 'Operator aktif': 1, 'Undangan terbuka': 1})

    def test_merchant_sidebar_includes_reference_menu_without_dead_links(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, 'id="workspace-navigation"')
        self.assertContains(response, 'id="workspace-sidebar"')
        self.assertContains(response, 'data-sidebar-open aria-controls="workspace-sidebar" aria-expanded="false"')
        self.assertContains(response, 'data-sidebar-collapse aria-controls="workspace-navigation" aria-expanded="true"')
        self.assertContains(response, 'data-sidebar-close aria-label="Tutup menu toko"')
        self.assertContains(response, 'data-sidebar-backdrop aria-hidden="true" hidden')
        self.assertContains(response, '/static/dashboard/navigation.js')
        for stylesheet in ('core/css/theme.css', 'vendor/remixicon/remixicon.css', 'dashboard/theme.css', 'dashboard/layout.css', 'dashboard/components.css', 'dashboard/pages.css'):
            self.assertContains(response, f'/static/{stylesheet}')
        self.assertContains(response, f'<a href="{reverse("app:profile")}" title="Profil saya"><i class="ri-user-3-line" aria-hidden="true"></i> <span class="workspace-nav-label">Profil saya</span></a>', html=True)
        self.assertContains(response, 'ri-box-3-line')
        for label, icon in (
            ('Pesanan', 'shopping-bag-3'), ('Chat', 'chat-3'), ('Pemasaran', 'megaphone'),
            ('Keuangan', 'wallet-3'), ('Laporan', 'bar-chart'), ('Bantuan', 'question'), ('Dokumentasi', 'book-open'),
        ):
            with self.subTest(label=label):
                self.assertContains(response, f'<span class="workspace-nav-pending"><i class="ri-{icon}-line" aria-hidden="true"></i> <span class="workspace-nav-label">{label}</span></span>', html=True)
        for label in ('Semua Produk', 'Kategori', 'Tag', 'Brand'):
            with self.subTest(label=label):
                self.assertContains(response, f'<span class="workspace-nav-pending">{label}</span>', html=True)
        self.assertContains(
            response,
            f'<a href="{reverse("app:dashboard_settings", args=[self.store.slug])}" title="Pengaturan"><i class="ri-settings-3-line" aria-hidden="true"></i> <span class="workspace-nav-label">Pengaturan</span></a>',
            html=True,
        )

    def test_customer_profile_never_exposes_merchant_navigation(self):
        customer = get_user_model().objects.create_user('customer-profile', 'customer-profile@example.test', self.password)
        Customer.objects.create(user=customer, store=self.store)
        profile_url = reverse('app:profile')
        self.assertRedirects(self.client.get(profile_url), f'{self.login_url}?next={profile_url}')
        self.client.force_login(customer)

        response = self.client.get(profile_url)
        self.assertContains(response, customer.email)
        self.assertNotContains(response, self.store.name)
        self.assertNotContains(response, reverse('app:store_dashboard', args=[self.store.slug]))
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)

    def test_profile_updates_only_the_current_users_name(self):
        self.client.force_login(self.operator)
        url = reverse('app:profile')
        self.assertRedirects(self.client.post(url, {
            'action': 'details',
            'first_name': 'Rani',
            'last_name': 'Putri',
            'email': 'other@example.test',
            'user': self.owner.pk,
            'is_staff': 'on',
        }), url)
        self.operator.refresh_from_db()
        self.owner.refresh_from_db()
        self.assertEqual(self.operator.get_full_name(), 'Rani Putri')
        self.assertEqual(self.operator.email, 'operator@example.test')
        self.assertFalse(self.operator.is_staff)
        self.assertEqual(self.owner.first_name, 'Pemilik')

    def test_profile_password_change_requires_current_password_and_keeps_session(self):
        self.client.force_login(self.operator)
        url = reverse('app:profile')
        new_password = 'Kata-Sandi-Pengganti!42'
        data = {'action': 'password', 'new_password1': new_password, 'new_password2': new_password}
        response = self.client.post(url, {**data, 'old_password': 'salah'})
        self.assertTrue(response.context['password_form'].has_error('old_password'))
        self.operator.refresh_from_db()
        self.assertTrue(self.operator.check_password(self.password))

        self.assertRedirects(self.client.post(url, {**data, 'old_password': self.password}), url)
        self.operator.refresh_from_db()
        self.assertTrue(self.operator.check_password(new_password))
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 200)

    def test_cross_store_urls_and_settings_post_are_blocked(self):
        other_owner = get_user_model().objects.create_user('foreign-owner', 'foreign-owner@example.test')
        other_merchant = Merchant.objects.create(user=other_owner, status=Merchant.Status.ACTIVE)
        foreign_store = Store.objects.create(merchant=other_merchant, name='Toko Asing', slug='toko-asing', status=Store.Status.ACTIVE)
        self.client.force_login(self.owner)

        for name in ('store_dashboard', 'dashboard_customers', 'dashboard_settings'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(f'app:{name}', args=[foreign_store.slug])).status_code, 404)
        url = reverse('app:dashboard_settings', args=[foreign_store.slug])
        self.assertEqual(self.client.post(url, {'name': 'Nama baru'}).status_code, 404)
        foreign_store.refresh_from_db()
        self.assertEqual(foreign_store.name, 'Toko Asing')

    def test_store_admin_can_edit_contact_info_but_cannot_change_tenant_fields(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.operator)
        url = reverse('app:dashboard_settings', args=[self.store.slug])
        data = {
            'name': 'Toko Baru',
            'email': 'kontak@example.test',
            'description': 'Deskripsi baru',
            'phone': '+6281234567890',
            'status': Store.Status.SUSPENDED,
            'merchant': '9999',
            'slug': 'subdomain-baru',
        }
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertContains(self.client.get(url), 'Pengaturan toko')
        data['csrfmiddlewaretoken'] = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertRedirects(self.client.post(url, data), url)
        self.store.refresh_from_db()
        self.operator.refresh_from_db()
        self.assertEqual(self.store.name, data['name'])
        self.assertEqual(self.store.email, data['email'])
        self.assertEqual(self.store.slug, 'toko-utama')
        self.assertEqual(self.store.status, Store.Status.ACTIVE)
        self.assertEqual(self.store.merchant, self.merchant)
        self.assertEqual(self.operator.email, 'operator@example.test')

        StoreMember.objects.filter(pk=self.membership.pk).update(role=StoreRole.FINANCE)
        self.assertEqual(self.client.post(url, {**data, 'name': 'Perubahan ditolak'}).status_code, 403)
        self.store.refresh_from_db()
        self.assertEqual(self.store.name, 'Toko Baru')

    def test_customer_search_and_pagination_stay_scoped_to_selected_store(self):
        User = get_user_model()
        other_store = Store.objects.create(merchant=self.merchant, name='Toko Cadangan', slug='toko-cadangan')
        for number in range(21):
            person = User.objects.create_user(f'client{number}', f'hasil{number}@example.test')
            Customer.objects.create(user=person, store=self.store)
        foreign_person = User.objects.create_user('foreign-client', 'hasil-luar@example.test')
        Customer.objects.create(user=foreign_person, store=other_store)
        self.client.force_login(self.owner)

        url = reverse('app:dashboard_customers', args=[self.store.slug])
        response = self.client.get(url, {'q': 'hasil'})
        self.assertContains(response, '?q=hasil&amp;page=2')
        self.assertNotContains(response, foreign_person.email)
        self.assertEqual(response.context['page'].paginator.count, 21)
        self.assertEqual(len(self.client.get(url, {'q': 'hasil', 'page': 2}).context['page']), 1)

    @override_settings(STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
    def test_store_settings_validate_logo_and_leave_it_in_place_on_text_only_edit(self):
        self.client.force_login(self.owner)
        url = reverse('app:dashboard_settings', args=[self.store.slug])

        gif = BytesIO()
        Image.new('RGB', (8, 8), 'green').save(gif, format='GIF')
        response = self.client.post(url, {
            'name': self.store.name,
            'logo': SimpleUploadedFile('logo.gif', gif.getvalue(), content_type='image/gif'),
        })
        self.assertContains(response, 'Gunakan format JPG, PNG, atau WebP.')
        self.store.refresh_from_db()
        self.assertFalse(self.store.logo)

        png = BytesIO()
        Image.new('RGB', (8, 8), 'green').save(png, format='PNG')
        self.assertRedirects(self.client.post(url, {
            'name': self.store.name,
            'logo': SimpleUploadedFile('logo.png', png.getvalue(), content_type='image/png'),
        }), url)
        self.store.refresh_from_db()
        logo_path = self.store.logo.name
        self.assertTrue(default_storage.exists(logo_path))
        self.assertRedirects(self.client.post(url, {'name': 'Nama baru'}), url)
        self.store.refresh_from_db()
        self.assertEqual(self.store.logo.name, logo_path)

    def test_remember_me_controls_cookie_expiry_and_login_ignores_next(self):
        response = self.client.post(f'{self.login_url}?next=https://example.test/', {
            'email': self.owner.email,
            'password': self.password,
            'remember_me': 'on',
        })
        self.assertRedirects(response, self.dashboard_url)
        self.assertEqual(int(response.cookies[settings.SESSION_COOKIE_NAME]['max-age']), settings.SESSION_COOKIE_AGE)
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.client.post(self.logout_url)

        response = self.submit_login(self.owner.email)
        self.assertRedirects(response, self.dashboard_url)
        self.assertEqual(response.cookies[settings.SESSION_COOKIE_NAME]['max-age'], '')
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_logout_requires_post_and_csrf_and_ends_session(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.get(self.login_url)
        csrf_token = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(self.submit_login(self.owner.email).status_code, 403)
        self.assertRedirects(self.submit_login(self.owner.email, csrfmiddlewaretoken=csrf_token), self.dashboard_url)
        session_key = self.client.session.session_key

        self.assertEqual(self.client.get(self.logout_url).status_code, 405)
        self.assertEqual(self.client.post(self.logout_url).status_code, 403)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 200)

        csrf_token = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertRedirects(self.client.post(self.logout_url, {'csrfmiddlewaretoken': csrf_token}), self.login_url)
        self.assertFalse(self.client.session.exists(session_key))
        self.assertRedirects(self.client.get(self.dashboard_url), f'{self.login_url}?next={self.dashboard_url}')

    def test_registration_still_creates_pending_merchant_and_draft_store(self):
        registration = {
            'name': 'Toko Baru',
            'slug': 'toko-baru',
            'phone': '+6281234567890',
            'email': 'registration@example.test',
        }
        register_url = reverse('app:register')
        response = self.client.post(register_url, {**registration, 'password1': self.password, 'password2': 'different', 'terms': 'on'})
        self.assertContains(response, 'Konfirmasi password tidak sesuai.')
        self.assertFalse(Store.objects.filter(slug=registration['slug']).exists())

        response = self.client.post(register_url, {**registration, 'password1': self.password, 'password2': self.password, 'terms': 'on'})
        self.assertRedirects(response, reverse('app:confirm_email'))
        store = Store.objects.get(slug=registration['slug'])
        self.assertEqual(store.status, Store.Status.DRAFT)
        self.assertEqual(store.merchant.status, Merchant.Status.PENDING)
        self.assertTrue(store.owner.check_password(self.password))
        self.assertIsNotNone(store.owner.profile.terms_accepted_at)


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'verification-tests'}},
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
class MerchantEmailVerificationTests(TestCase):
    password = 'Password-Tes!75380'

    def setUp(self):
        cache.clear()
        self.login_url = reverse('app:login')
        self.confirm_url = reverse('app:confirm_email')
        self.register_url = reverse('app:register')

    def register(self, **fields):
        email = 'verify-merchant@example.test'
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.register_url, {
                'name': 'Toko Verifikasi',
                'slug': 'toko-verifikasi',
                'phone': '+6281234567890',
                'email': email,
                'password1': self.password,
                'password2': self.password,
                'terms': 'on',
                **fields,
            })
        self.assertRedirects(response, self.confirm_url)
        return get_user_model().objects.get(email=email)

    def emailed_code(self):
        return next(line for line in mail.outbox[-1].body.splitlines() if re.fullmatch(r'[0-9]{6}', line))

    def make_logo(self):
        image = BytesIO()
        Image.new('RGB', (8, 8), 'green').save(image, format='PNG')
        return SimpleUploadedFile('logo.png', image.getvalue(), content_type='image/png')

    def test_registration_uses_one_form_and_two_urls(self):
        self.assertEqual(self.register_url, '/register/')
        self.assertEqual(self.confirm_url, '/register/verify/')
        for path in ('/register/password/', '/register/success/', '/verify-email/', '/verify-email/resend/'):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(path)

        response = self.client.get(self.register_url)
        self.assertContains(response, 'name="password1"')
        self.assertContains(response, 'name="logo"')

        user = self.register(logo=self.make_logo(), description='Deskripsi toko')
        store = user.merchant.stores.get()
        self.assertEqual(store.description, 'Deskripsi toko')
        self.assertTrue(default_storage.exists(store.logo.name))

    def test_registration_can_resume_form_with_logo_from_old_session(self):
        path = default_storage.save('temp/registration/logo.png', self.make_logo())
        session = self.client.session
        session['store_registration'] = {'name': 'Toko Lama', 'logo_path': path}
        session.save()

        self.assertContains(self.client.get(self.register_url), 'value="Toko Lama"')
        user = self.register(name='Toko Lama')
        self.assertTrue(default_storage.exists(user.merchant.stores.get().logo.name))
        self.assertFalse(default_storage.exists(path))

    def test_pending_registration_returns_to_otp_if_registration_is_reopened(self):
        user = self.register()
        self.assertRedirects(self.client.get(self.register_url), self.confirm_url)
        self.assertRedirects(self.client.post(self.register_url, {'email': 'another@example.test'}), self.confirm_url)
        self.assertContains(self.client.get(self.confirm_url), 'autocomplete="one-time-code"')
        self.assertFalse(get_user_model().objects.filter(email='another@example.test').exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIsNone(user.profile.email_verified_at)

    def test_duplicate_pending_registration_resumes_only_with_existing_password(self):
        user = self.register()
        store = user.merchant.stores.get()
        another_browser = Client()
        registration = {
            'name': 'Nama baru',
            'slug': store.slug,
            'phone': '+6281234567890',
            'email': user.email.upper(),
            'terms': 'on',
        }
        response = another_browser.post(self.register_url, {
            **registration, 'password1': 'Password-Salah!964', 'password2': 'Password-Salah!964',
        })
        self.assertContains(response, 'Email sudah terdaftar. Masuk atau lanjutkan verifikasi email.')
        self.assertIsNone(another_browser.session.get('merchant_email_verification'))

        cache.delete(f'merchant-email-otp:send:{user.pk}')
        with self.captureOnCommitCallbacks(execute=True):
            response = another_browser.post(self.register_url, {
                **registration, 'password1': self.password, 'password2': self.password,
            })
        self.assertRedirects(response, self.confirm_url)
        self.assertRedirects(another_browser.get(self.register_url), self.confirm_url)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(user.merchant.stores.count(), 1)
        store.refresh_from_db()
        self.assertEqual(store.name, 'Toko Verifikasi')
        self.assertNotIn(SESSION_KEY, another_browser.session)
        self.assertRedirects(another_browser.post(self.confirm_url, {'code': self.emailed_code()}), self.confirm_url)
        self.assertContains(another_browser.get(self.confirm_url), 'Toko berhasil dibuat!')

    def test_verification_page_recovers_pending_registration_after_a_lost_session(self):
        user = self.register()
        another_browser = Client(enforce_csrf_checks=True)
        response = another_browser.get(self.confirm_url)
        self.assertContains(response, 'Lanjutkan verifikasi email')
        self.assertNotContains(response, user.email)
        credentials = {'action': 'resume', 'email': user.email, 'password': self.password}
        self.assertEqual(another_browser.post(self.confirm_url, credentials).status_code, 403)

        credentials['csrfmiddlewaretoken'] = another_browser.cookies[settings.CSRF_COOKIE_NAME].value
        response = another_browser.post(self.confirm_url, {**credentials, 'password': 'password-salah'})
        self.assertContains(response, 'Verifikasi tidak dapat dilanjutkan')
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn(SESSION_KEY, another_browser.session)

        cache.delete(f'merchant-email-otp:send:{user.pk}')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(another_browser.post(self.confirm_url, credentials), self.confirm_url)
        self.assertContains(another_browser.get(self.confirm_url), 'autocomplete="one-time-code"')
        self.assertEqual(len(mail.outbox), 2)
        self.assertNotIn(SESSION_KEY, another_browser.session)

    def test_verified_registration_cannot_be_resumed_or_duplicated(self):
        user = self.register()
        self.client.post(self.confirm_url, {'code': self.emailed_code()})
        another_browser = Client()
        response = another_browser.post(self.confirm_url, {'action': 'resume', 'email': user.email, 'password': self.password})
        self.assertContains(response, 'Verifikasi tidak dapat dilanjutkan')
        response = another_browser.post(self.register_url, {
            'name': 'Toko Duplikat',
            'slug': 'toko-duplikat',
            'phone': '+6281234567890',
            'email': user.email,
            'password1': self.password,
            'password2': self.password,
            'terms': 'on',
        })
        self.assertContains(response, 'Email sudah terdaftar')
        self.assertFalse(Store.objects.filter(slug='toko-duplikat').exists())
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(DEBUG=True)
    def test_registration_email_must_be_confirmed_before_login_even_in_development(self):
        with patch('app.services.verification.secrets.randbelow', return_value=3492):
            user = self.register()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [user.email])
        code = self.emailed_code()
        self.assertEqual(code, '003492')
        self.assertNotIn('http', mail.outbox[0].body)
        self.assertRedirects(self.client.post(self.login_url, {'email': user.email, 'password': self.password}), self.confirm_url)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertRedirects(self.client.get(reverse('app:merchant_dashboard')), f'{self.login_url}?next=/dashboard/')

        response = self.client.get(self.confirm_url)
        self.assertContains(response, user.email)
        self.assertContains(response, 'autocomplete="one-time-code"')
        self.assertNotContains(response, 'type="password"')
        self.assertIsNone(user.profile.email_verified_at)
        response = self.client.post(self.confirm_url, {'code': '999999'})
        self.assertContains(response, 'Kode salah')
        self.assertNotContains(response, '999999')

        self.assertRedirects(self.client.post(self.confirm_url, {'code': code}), self.confirm_url)
        self.assertContains(self.client.get(self.confirm_url), 'Toko berhasil dibuat!')
        self.assertNotIn(SESSION_KEY, self.client.session)
        user.profile.refresh_from_db()
        user.merchant.refresh_from_db()
        self.assertIsNotNone(user.profile.email_verified_at)
        self.assertEqual(user.merchant.status, Merchant.Status.ACTIVE)
        self.assertIsNotNone(user.merchant.activated_at)
        self.assertEqual(user.merchant.stores.get().status, Store.Status.DRAFT)
        self.assertRedirects(self.client.post(self.confirm_url, {'code': code}), self.confirm_url)
        self.assertRedirects(
            self.client.post(self.login_url, {'email': user.email, 'password': self.password}),
            reverse('app:merchant_dashboard'),
        )

    def test_expired_code_cannot_verify_an_account(self):
        with override_settings(EMAIL_OTP_MAX_AGE=0):
            user = self.register()

        self.assertContains(self.client.post(self.confirm_url, {'code': self.emailed_code()}), 'Kode salah')
        self.assertIsNone(user.profile.email_verified_at)

    def test_verification_requires_the_original_browser_challenge(self):
        user = self.register()
        code = self.emailed_code()
        another_browser = Client()
        self.assertRedirects(another_browser.post(self.confirm_url, {'code': code}), self.confirm_url)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(another_browser.post(self.login_url, {'email': user.email, 'password': self.password}), self.confirm_url)
        self.assertContains(another_browser.post(self.confirm_url, {'code': code}), 'Kode salah')
        self.assertRedirects(self.client.post(self.confirm_url, {'code': code}), self.confirm_url)

    def test_otp_submission_and_resend_require_csrf(self):
        self.register()
        code = self.emailed_code()
        client = Client(enforce_csrf_checks=True)
        session_cookie = settings.SESSION_COOKIE_NAME
        client.cookies[session_cookie] = self.client.cookies[session_cookie].value

        self.assertEqual(client.post(self.confirm_url, {'code': code}).status_code, 403)
        self.assertEqual(client.post(self.confirm_url, {'action': 'resend'}).status_code, 403)
        client.get(self.confirm_url)
        csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertRedirects(
            client.post(self.confirm_url, {'code': code, 'csrfmiddlewaretoken': csrf_token}),
            self.confirm_url,
        )

    def test_email_change_invalidates_the_pending_challenge(self):
        user = self.register()
        user.email = 'changed@example.test'
        user.save(update_fields=['email'])
        self.assertRedirects(self.client.post(self.confirm_url, {'code': self.emailed_code()}), self.confirm_url)
        self.assertIsNone(user.profile.email_verified_at)

    def test_resend_obeys_cooldown_and_replaces_the_previous_code(self):
        with patch('app.services.verification.secrets.randbelow', side_effect=[123456, 123457]):
            user = self.register()
            original = self.emailed_code()
            self.assertContains(self.client.get(self.confirm_url), 'name="action" value="resend"')
            self.assertRedirects(self.client.post(self.confirm_url, {'action': 'resend'}), self.confirm_url)
            self.assertEqual(len(mail.outbox), 1)

            cache.delete(f'merchant-email-otp:send:{user.pk}')
            self.assertRedirects(self.client.post(self.confirm_url, {'action': 'resend'}), self.confirm_url)
        self.assertEqual(len(mail.outbox), 2)
        self.assertContains(self.client.post(self.confirm_url, {'code': original}), 'Kode salah')
        self.assertRedirects(
            self.client.post(self.confirm_url, {'code': self.emailed_code()}),
            self.confirm_url,
        )

    @override_settings(EMAIL_OTP_MAX_ATTEMPTS=2)
    def test_attempt_limit_disables_an_otp_even_with_the_correct_code(self):
        with patch('app.services.verification.secrets.randbelow', return_value=123456):
            user = self.register()
        for submitted in ('000001', '000002', self.emailed_code()):
            self.assertContains(self.client.post(self.confirm_url, {'code': submitted}), 'Kode salah')
        self.assertIsNone(user.profile.email_verified_at)

    def test_operator_can_request_verification_without_a_profile(self):
        User = get_user_model()
        owner = User.objects.create_user('active-owner', 'active-owner@example.test')
        merchant = Merchant.objects.create(user=owner, status=Merchant.Status.ACTIVE)
        store = Store.objects.create(merchant=merchant, name='Toko Operator', slug='toko-operator', status=Store.Status.ACTIVE)
        operator = User.objects.create_user('new-operator', 'new-operator@example.test', self.password)
        StoreMember.objects.create(store=store, user=operator, role=StoreRole.FINANCE)
        credentials = {'email': operator.email, 'password': self.password}

        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(self.login_url, credentials), self.confirm_url)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(len(mail.outbox), 1)
        self.assertRedirects(self.client.post(self.confirm_url, {'code': self.emailed_code()}), self.login_url)
        self.assertTrue(UserProfile.objects.get(user=operator).is_email_verified)
        self.assertRedirects(self.client.post(self.login_url, credentials), reverse('app:merchant_dashboard'))

    def test_smtp_failure_preserves_registration_for_resend(self):
        with patch('app.services.verification.send_mail', side_effect=SMTPException), self.assertLogs(
            'app.services.verification', level='WARNING',
        ):
            user = self.register()
        self.assertEqual(user.merchant.status, Merchant.Status.PENDING)
        self.assertIsNone(user.profile.email_verified_at)

        cache.clear()
        self.assertRedirects(self.client.post(self.confirm_url, {'action': 'resend'}), self.confirm_url)
        self.assertEqual(mail.outbox[0].to, [user.email])

    def test_resend_without_a_pending_challenge_does_not_send_email(self):
        customer = get_user_model().objects.create_user('customer-only', 'customer-only@example.test', self.password)
        for email in (customer.email, 'unknown@example.test'):
            with self.subTest(email=email):
                self.assertRedirects(
                    self.client.post(self.confirm_url, {'action': 'resend', 'email': email, 'password': self.password}),
                    self.confirm_url,
                )
        self.assertEqual(len(mail.outbox), 0)

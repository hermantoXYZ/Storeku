import re
from datetime import timedelta
from io import BytesIO
from smtplib import SMTPException
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from PIL import Image

from app.models import ROLE_CHOICES, Customer, Merchant, Product, ProductCategory, ProductTag, Store, StoreInvitation, StoreMember, UserProfile
from app.permissions import accessible_stores


@override_settings(DEBUG=True, STOREFRONT_DOMAIN='localhost', ALLOWED_HOSTS=['.localhost', 'testserver'])
class StorefrontRegistrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        for slug, name, status in (
            ('toko-satu', 'Toko Satu', 'active'),
            ('toko-dua', 'Toko Dua', 'active'),
            ('toko-draf', 'Toko Draf', 'draft'),
        ):
            owner = User.objects.create_user(f'owner-{slug}')
            UserProfile.objects.create(user=owner, email_verified_at=timezone.now())
            Store.objects.create(merchant=Merchant.objects.create(user=owner, status='active'), name=name, slug=slug, status=status)

    def setUp(self):
        cache.clear()
        self.data = {
            'first_name': 'Pembeli', 'last_name': 'Satu', 'phone': '',
            'email': 'pembeli@example.test',
            'password1': 'Sandipertama!87542', 'password2': 'Sandipertama!87542',
        }

    def test_platform_registration_shows_only_published_store_links(self):
        root = self.client.get('/register/', headers={'host': 'localhost:8000'})
        self.assertContains(root, 'http://toko-satu.localhost:8000/register/')
        self.assertContains(root, 'http://toko-dua.localhost:8000/register/')
        self.assertNotContains(root, 'Toko Draf')
        self.assertContains(self.client.get('/merchant/register/'), 'Buat toko', status_code=200)
        first_host = {'host': 'toko-satu.localhost:8000'}
        self.assertContains(self.client.get('/register/', headers=first_host), 'Daftar pelanggan')
        self.assertEqual(self.client.get('/merchant/register/', headers=first_host).status_code, 404)
        self.assertEqual(self.client.get('/register/', headers={'host': 'toko-draf.localhost:8000'}).status_code, 404)

    def test_customer_can_register_with_the_same_email_in_two_stores(self):
        first, second = Client(), Client()
        host1, host2 = {'host': 'toko-satu.localhost'}, {'host': 'toko-dua.localhost'}
        other_password = 'Sandikedua!74629'
        second_data = {**self.data, 'last_name': 'Dua', 'password1': other_password, 'password2': other_password}
        self.assertRedirects(first.post('/register/', self.data, headers=host1), '/register/verify/', fetch_redirect_response=False)
        self.assertRedirects(second.post('/register/', second_data, headers=host2), '/register/verify/', fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 2)
        first_code, second_code = [re.search(r'\b\d{6}\b', msg.body).group() for msg in mail.outbox]
        customers = list(Customer.objects.filter(email=self.data['email']).select_related('user').order_by('store__slug'))
        self.assertEqual(len({customer.user_id for customer in customers}), 2)
        self.assertTrue(all(not customer.user.email for customer in customers))

        wrong_store = first.post('/register/verify/', {'code': first_code}, headers=host2)
        self.assertRedirects(wrong_store, '/login/', fetch_redirect_response=False)
        self.assertRedirects(first.post('/register/verify/', {'code': first_code}, headers=host1), '/login/', fetch_redirect_response=False)
        self.assertRedirects(second.post('/register/verify/', {'code': second_code}, headers=host2), '/login/', fetch_redirect_response=False)
        repeat = Client().post('/register/', self.data, headers=host1)
        self.assertContains(repeat, 'Email sudah dipakai di toko ini.')
        self.assertEqual(Customer.objects.filter(email=self.data['email']).count(), 2)

        credentials = {'email': self.data['email'], 'password': self.data['password1']}
        self.assertContains(first.post('/login/', credentials, headers=host2), 'Tidak dapat masuk')
        self.assertRedirects(first.post('/login/', credentials, headers=host1), '/', fetch_redirect_response=False)
        self.assertContains(first.get('/', headers=host1), 'Pembeli Satu')
        self.assertNotContains(first.get('/', headers=host2), 'Pembeli Satu')
        self.assertRedirects(second.post('/login/', {**credentials, 'password': other_password}, headers=host2), '/', fetch_redirect_response=False)
        self.assertContains(second.get('/', headers=host2), 'Pembeli Dua')
        self.assertRedirects(first.post('/logout/', headers=host1), '/login/', fetch_redirect_response=False)
        self.assertNotIn(SESSION_KEY, first.session)
        self.assertContains(second.get('/', headers=host2), 'Pembeli Dua')

    def test_verified_merchant_can_publish_draft_store_for_registration(self):
        store = Store.objects.get(slug='toko-draf')
        self.client.force_login(store.owner)
        url = reverse('app:publish_store', args=[store.slug])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse('app:store_dashboard', args=[store.slug]))
        store.refresh_from_db()
        self.assertEqual(store.status, 'active')
        self.assertContains(self.client.get('/register/', headers={'host': 'toko-draf.localhost'}), 'Daftar pelanggan')


class PlatformDashboardTests(TestCase):
    password = 'Platform-Tes!6852'

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.superuser = User.objects.create_superuser('platform', 'platform@example.test', cls.password)
        cls.staff = User.objects.create_user('staff', 'staff@example.test', cls.password, is_staff=True)
        cls.owner = User.objects.create_user('merchant', 'merchant@example.test')
        UserProfile.objects.create(user=cls.owner, email_verified_at=timezone.now())
        merchant = Merchant.objects.create(user=cls.owner, status='active')
        cls.store = Store.objects.create(
            merchant=merchant, name='Toko Aktif', slug='toko-aktif', status='active',
        )
        pending_owner = User.objects.create_user('pending', 'pending@example.test')
        pending_merchant = Merchant.objects.create(user=pending_owner)
        Store.objects.create(merchant=pending_merchant, name='Toko Draf', slug='toko-draf')

    def setUp(self):
        self.panel_url = reverse('app:admin_dashboard')

    def test_platform_dashboard_uses_its_own_login_and_ignores_external_next(self):
        login_url = reverse('app:admin_login')
        self.assertRedirects(self.client.get(self.panel_url), login_url)
        login_page = self.client.get(login_url)
        self.assertContains(login_page, f'action="{login_url}"')
        self.assertNotContains(login_page, reverse('admin:login'))
        self.assertRedirects(self.client.post(f'{login_url}?next=https://example.test', {
            'username': self.superuser.username,
            'password': self.password,
        }), self.panel_url)

    def test_platform_login_rejects_staff_without_superuser_privileges(self):
        result = self.client.post(reverse('app:admin_login'), {'username': self.staff.username, 'password': self.password})
        self.assertTrue(result.context['form'].non_field_errors())
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_platform_logout_is_csrf_protected_and_returns_to_its_own_login(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.superuser)
        logout_url = reverse('app:admin_logout')
        login_url = reverse('app:admin_login')
        self.assertEqual(self.client.get(logout_url).status_code, 405)
        self.assertEqual(self.client.post(logout_url).status_code, 403)
        self.client.get(self.panel_url)
        csrf_token = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertRedirects(self.client.post(logout_url, {'csrfmiddlewaretoken': csrf_token}), login_url)
        self.assertRedirects(self.client.get(self.panel_url), login_url)

    def test_platform_dashboard_requires_a_superuser_with_staff_access(self):
        non_staff_superuser = get_user_model().objects.create_user('non-staff-superuser', is_superuser=True)
        for user in (self.owner, self.staff, non_staff_superuser):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.panel_url).status_code, 403)
                self.assertEqual(self.client.get(reverse('app:admin_directory', args=['pengguna'])).status_code, 403)
                self.client.logout()

        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse('app:merchant_dashboard')), f'href="{self.panel_url}"')

    def test_platform_overview_uses_real_counts_and_links_only_to_its_own_panel(self):
        self.client.force_login(self.superuser)
        response = self.client.get(self.panel_url)
        metrics = {item['label']: item['value'] for item in response.context['metrics']}
        self.assertEqual(metrics, {'Toko': 2, 'Akun pengguna': 4})
        self.assertEqual(response.context['store_counts'], {'Aktif': 1, 'Draf': 1, 'Tidak aktif': 0, 'Ditangguhkan': 0})
        self.assertContains(response, self.store.name)
        self.assertContains(response, f'{reverse("app:admin_directory", args=["toko"])}?q={self.store.slug}')
        self.assertContains(response, reverse('app:admin_directory', args=['pengguna']))
        self.assertNotContains(response, reverse('app:admin_directory', args=['merchant']))
        self.assertNotContains(response, 'href="/admin/')
        self.assertNotContains(response, 'action="/admin/')
        self.assertContains(response, '/static/dashboard/components.css')
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertEqual(self.client.post(self.panel_url).status_code, 405)

    def test_platform_directories_support_search_and_keep_native_admin_links_out(self):
        self.client.force_login(self.superuser)
        for section in ('toko', 'pengguna', 'keanggotaan', 'pelanggan'):
            with self.subTest(section=section):
                response = self.client.get(reverse('app:admin_directory', args=[section]))
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'href="/admin/')
        stores_url = reverse('app:admin_directory', args=['toko'])
        response = self.client.get(stores_url, {'q': self.store.slug})
        self.assertContains(response, self.store.name)
        self.assertNotContains(response, 'Toko Draf')
        self.assertEqual(list(response.context['page']), [self.store])
        self.assertContains(response, f'<td>{self.owner.email}</td>', html=True)
        self.assertContains(response, '<td>Active</td>', count=2, html=True)

        customer_user = get_user_model().objects.create_user('customer')
        customer = Customer.objects.create(user=customer_user, store=self.store, email='customer@example.test', status='blocked')
        customers_url = reverse('app:admin_directory', args=['pelanggan'])
        response = self.client.get(customers_url, {'q': customer.email})
        self.assertEqual(list(response.context['page']), [customer])
        self.assertContains(response, f'<td>{customer.email}</td>', html=True)
        self.assertContains(response, f'<td>{customer.get_status_display()}</td>', html=True)
        self.assertContains(self.client.get(customers_url, {'q': 'tanpa-hasil'}), 'Belum ada data yang cocok.')
        users_url = reverse('app:admin_directory', args=['pengguna'])
        self.assertContains(self.client.get(users_url, {'q': customer.email}), f'<td>{customer.email}</td>', html=True)

        legacy_url = reverse('app:admin_directory', args=['merchant'])
        self.assertRedirects(self.client.get(legacy_url, {'q': self.owner.email}), f'{stores_url}?q=merchant%40example.test')
        self.assertEqual(self.client.get(reverse('app:admin_directory', args=['invalid'])).status_code, 404)

    def test_database_rejects_adding_two_stores_to_the_same_merchant(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Store.objects.create(merchant=self.store.merchant, name='Toko Kedua', slug='toko-kedua')
        self.assertEqual(self.store.merchant.stores.count(), 1)

    def test_django_admin_explains_why_a_second_store_cannot_be_added(self):
        self.client.force_login(self.superuser)
        response = self.client.post(reverse('admin:app_store_add'), {
            'merchant': self.store.merchant_id,
            'name': 'Toko Kedua',
            'slug': 'toko-kedua',
            'status': 'draft',
        })
        self.assertContains(response, 'Merchant ini sudah memiliki satu toko.')
        self.assertEqual(self.store.merchant.stores.count(), 1)


class StoreProductTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user('catalog-owner')
        cls.warehouse = User.objects.create_user('catalog-warehouse')
        other_owner = User.objects.create_user('other-owner')
        for user in (cls.owner, cls.warehouse, other_owner):
            UserProfile.objects.create(user=user, email_verified_at=timezone.now())
        cls.store = Store.objects.create(merchant=Merchant.objects.create(user=cls.owner, status='active'), name='Toko Katalog', slug='toko-katalog', status='active')
        other_store = Store.objects.create(merchant=Merchant.objects.create(user=other_owner, status='active'), name='Toko Lain', slug='toko-lain', status='active')
        cls.foreign_product = Product.objects.create(store=other_store, nama_product='Produk toko lain', harga=10000)
        StoreMember.objects.create(user=cls.warehouse, store=cls.store, role='warehouse')

    def setUp(self):
        self.list_url = reverse('app:product_list', args=[self.store.slug])
        self.add_url = reverse('app:product_add', args=[self.store.slug])
        self.data = {'nama_product': 'Tas kain', 'harga': '75000', 'harga_sale': '50000', 'status_product': 'active'}
        self.client.force_login(self.owner)

    def gambar(self, name):
        buffer = BytesIO()
        Image.new('RGB', (8, 8)).save(buffer, format='PNG')
        return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')

    def test_owner_can_add_search_and_edit_product_with_multiple_images(self):
        response = self.client.post(self.add_url, {**self.data, 'gambar': [self.gambar('a.png'), self.gambar('b.png')]})
        self.assertRedirects(response, self.list_url)
        product = self.store.products.get()
        first, second = product.images.all()
        self.assertContains(self.client.get(self.list_url, {'q': 'tas'}), first.gambar.url)
        self.assertContains(self.client.get(self.list_url, {'q': 'absen'}), 'tidak ditemukan')
        edit_url = reverse('app:product_edit', args=[self.store.slug, product.pk])
        self.assertContains(self.client.get(edit_url), second.gambar.url)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(edit_url, {**self.data, 'ringkasan_singkat': 'Tas belanja', 'hapus_gambar': [first.pk]})
        self.assertRedirects(response, edit_url)
        product.refresh_from_db()
        self.assertEqual(product.ringkasan_singkat, 'Tas belanja')
        self.assertEqual(list(product.images.all()), [second])
        self.assertFalse(default_storage.exists(first.gambar.name))

    def test_invalid_second_image_and_invalid_sale_do_not_create_a_product(self):
        invalid = SimpleUploadedFile('rusak.png', b'bukan gambar', content_type='image/png')
        response = self.client.post(self.add_url, {**self.data, 'harga_sale': '80000', 'gambar': [self.gambar('a.png'), invalid]})
        self.assertEqual(response.status_code, 200)
        self.assertIn('gambar', response.context['form'].errors)
        self.assertIn('harga_sale', response.context['form'].errors)
        self.assertFalse(self.store.products.exists())

    def test_products_and_images_from_another_store_cannot_be_edited(self):
        product = Product.objects.create(store=self.store, nama_product='Tas kain', harga=75000)
        foreign_image = self.foreign_product.images.create(gambar=self.gambar('foreign.png'))
        self.assertNotContains(self.client.get(self.list_url), self.foreign_product.nama_product)
        for store in (self.store, self.foreign_product.store):
            with self.subTest(store=store.slug):
                unknown_url = reverse('app:product_edit', args=[store.slug, self.foreign_product.pk])
                self.assertEqual(self.client.get(unknown_url).status_code, 404)
        edit_url = reverse('app:product_edit', args=[self.store.slug, product.pk])
        response = self.client.post(edit_url, {**self.data, 'hapus_gambar': [foreign_image.pk]})
        self.assertIn('hapus_gambar', response.context['form'].errors)
        self.assertTrue(self.foreign_product.images.filter(pk=foreign_image.pk).exists())

    def test_warehouse_can_read_catalog_and_expired_sale_uses_normal_price(self):
        product = Product.objects.create(store=self.store, nama_product='Tas kain', harga=75000, harga_sale=50000, berakhir_pada=timezone.now() - timedelta(minutes=1))
        self.assertEqual(product.harga_saat_ini, product.harga)
        product.berakhir_pada = timezone.now() + timedelta(minutes=1)
        self.assertEqual(product.harga_saat_ini, product.harga_sale)
        self.client.force_login(self.warehouse)
        self.assertContains(self.client.get(self.list_url), product.nama_product)
        self.assertEqual(self.client.post(self.add_url, self.data).status_code, 403)
        edit_url = reverse('app:product_edit', args=[self.store.slug, product.pk])
        self.assertEqual(self.client.get(edit_url).status_code, 403)

    def test_owner_can_classify_products_and_combine_catalog_filters(self):
        category = self.store.product_categories.create(name='Aksesori')
        other_category = self.store.product_categories.create(name='Pakaian')
        tag = self.store.product_tags.create(name='Lokal')
        second_tag = self.store.product_tags.create(name='Hadiah')
        other_product = self.store.products.create(nama_product='Topi', harga=50000, kategori=other_category)
        other_product.tags.add(tag)

        response = self.client.post(self.add_url, {**self.data, 'kategori': category.pk, 'tags': [tag.pk, second_tag.pk]})
        self.assertRedirects(response, self.list_url)
        product = self.store.products.get(nama_product=self.data['nama_product'])
        self.assertEqual(product.kategori, category)
        self.assertCountEqual(product.tags.all(), [tag, second_tag])
        response = self.client.get(self.list_url, {'kategori': category.pk, 'tag': tag.pk})
        self.assertEqual(list(response.context['page']), [product])
        self.assertContains(response, 'Hadiah')

        edit_url = reverse('app:product_edit', args=[self.store.slug, product.pk])
        self.assertRedirects(self.client.post(edit_url, {**self.data, 'kategori': '', 'tags': [second_tag.pk]}), edit_url)
        product.refresh_from_db()
        self.assertIsNone(product.kategori_id)
        self.assertEqual(list(product.tags.all()), [second_tag])

    def test_classifications_are_scoped_to_the_store(self):
        other_store = self.foreign_product.store
        foreign_category = other_store.product_categories.create(name='Kategori lain')
        foreign_tag = other_store.product_tags.create(name='Tag lain')
        response = self.client.post(self.add_url, {**self.data, 'kategori': foreign_category.pk, 'tags': [foreign_tag.pk]})
        self.assertIn('kategori', response.context['form'].errors)
        self.assertIn('tags', response.context['form'].errors)
        self.assertFalse(self.store.products.exists())
        response = self.client.get(self.list_url, {'kategori': 'invalid', 'tag': foreign_tag.pk})
        self.assertIn('kategori', response.context['filters'].errors)
        self.assertIn('tag', response.context['filters'].errors)

        edit_url = reverse('app:product_classification_edit', args=[self.store.slug, 'tag', foreign_tag.pk])
        self.assertEqual(self.client.post(edit_url, {'action': 'delete'}).status_code, 404)
        self.assertTrue(ProductTag.objects.filter(pk=foreign_tag.pk).exists())

        self.client.force_login(self.warehouse)
        list_url = reverse('app:product_classification', args=[self.store.slug, 'category'])
        self.assertEqual(self.client.post(list_url, {'name': 'Aksesori'}).status_code, 403)

    def test_owner_can_manage_classifications_without_removing_products(self):
        product = self.store.products.create(nama_product='Tas', harga=50000)
        for kind, model in (('category', ProductCategory), ('tag', ProductTag)):
            with self.subTest(kind=kind):
                url = reverse('app:product_classification', args=[self.store.slug, kind])
                model.objects.create(store=self.foreign_product.store, name='Lokal')
                self.assertRedirects(self.client.post(url, {'name': 'Lokal'}), url)
                item = model.objects.get(store=self.store)
                self.assertContains(self.client.post(url, {'name': 'lokal'}), 'Nama ini sudah digunakan di toko ini.')
                edit_url = reverse('app:product_classification_edit', args=[self.store.slug, kind, item.pk])
                self.assertRedirects(self.client.post(edit_url, {'name': 'Buatan lokal'}), url)
                item.refresh_from_db()
                self.assertEqual(item.name, 'Buatan lokal')
                if kind == 'category':
                    product.kategori = item
                    product.save()
                else:
                    product.tags.add(item)
                self.assertRedirects(self.client.post(edit_url, {'action': 'delete'}), url)
                product.refresh_from_db()
                self.assertIsNone(product.kategori_id)
                self.assertFalse(product.tags.exists())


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
        cls.merchant = Merchant.objects.create(user=cls.owner, status='active')
        cls.store = Store.objects.create(merchant=cls.merchant, name='Toko Utama', slug='toko-utama', status='active')
        cls.membership = StoreMember.objects.create(store=cls.store, user=cls.operator, role='admin')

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
        for role, _ in ROLE_CHOICES:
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
        for status in ('inactive', 'suspended'):
            with self.subTest(status=status):
                Merchant.objects.filter(pk=self.merchant.pk).update(status=status)
                self.assert_login_denied(self.submit_login(self.owner.email))
                self.assert_login_denied(self.submit_login(self.operator.email))

    def test_inactive_suspended_or_invalid_membership_denies_operator(self):
        for status in ('inactive', 'suspended'):
            with self.subTest(status=status):
                StoreMember.objects.filter(pk=self.membership.pk).update(status=status)
                self.assert_login_denied(self.submit_login(self.operator.email))

        StoreMember.objects.filter(pk=self.membership.pk).update(status='active', role='invalid')
        self.assert_login_denied(self.submit_login(self.operator.email))

    def test_inactive_and_suspended_stores_deny_owner_and_operator(self):
        for status in ('inactive', 'suspended'):
            with self.subTest(status=status):
                Store.objects.filter(pk=self.store.pk).update(status=status)
                self.assert_login_denied(self.submit_login(self.owner.email))
                self.assert_login_denied(self.submit_login(self.operator.email))

    def test_active_owner_can_see_a_draft_store_but_operator_cannot(self):
        Store.objects.filter(pk=self.store.pk).update(status='draft')
        self.assert_login_denied(self.submit_login(self.operator.email))
        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        self.assertContains(self.client.get(self.dashboard_url), self.store.name)

    @override_settings(DEBUG=True, ALLOW_PENDING_MERCHANT_ONBOARDING=True)
    def test_pending_merchant_only_sees_owned_draft_in_development(self):
        Merchant.objects.filter(pk=self.merchant.pk).update(status='pending')
        Store.objects.filter(pk=self.store.pk).update(status='draft')
        self.assert_login_denied(self.submit_login(self.operator.email))
        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, self.store.name)
        self.assertContains(response, 'hanya tersedia untuk onboarding')
        self.store.refresh_from_db()
        self.merchant.refresh_from_db()
        self.assertEqual(self.store.status, 'draft')
        self.assertEqual(self.merchant.status, 'pending')

    def test_pending_merchant_cannot_sign_in_when_onboarding_exception_disabled(self):
        Merchant.objects.filter(pk=self.merchant.pk).update(status='pending')
        Store.objects.filter(pk=self.store.pk).update(status='draft')
        with override_settings(DEBUG=True, ALLOW_PENDING_MERCHANT_ONBOARDING=False):
            self.assert_login_denied(self.submit_login(self.owner.email))
        with override_settings(DEBUG=False, ALLOW_PENDING_MERCHANT_ONBOARDING=True):
            self.assert_login_denied(self.submit_login(self.owner.email))

    def test_customer_only_cannot_sign_in_or_open_dashboard(self):
        customer = get_user_model().objects.create_user('customer', 'customer@example.test', self.password)
        Customer.objects.create(user=customer, store=self.store, email=customer.email)
        self.assert_login_denied(self.submit_login(customer.email))
        self.client.force_login(customer)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)

    def test_email_and_user_uniqueness_for_store_customers(self):
        User = get_user_model()
        other_merchant = Merchant.objects.create(user=User.objects.create_user('other-customer-store-owner'))
        other_store = Store.objects.create(merchant=other_merchant, name='Toko Sebelah', slug='toko-sebelah')
        first = User.objects.create_user('customer-a', password='password-for-shop-a')
        second = User.objects.create_user('customer-b', password='password-for-shop-b')
        customer = Customer.objects.create(user=first, store=self.store, email='  Pembeli@Example.test ')
        other_customer = Customer.objects.create(user=second, store=other_store, email='pembeli@example.test')

        self.assertEqual(customer.email, other_customer.email)
        self.assertNotEqual(customer.user_id, other_customer.user_id)
        self.assertFalse(second.check_password('password-for-shop-a'))

        third = User.objects.create_user('customer-c')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Customer.objects.create(user=third, store=self.store, email='PEMBELI@example.test')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Customer.objects.create(user=first, store=other_store, email='lain@example.test')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Customer.objects.filter(pk=other_customer.pk).update(email='PEMBELI@example.test')

    def test_customer_email_matching_the_merchant_does_not_interfere_with_login(self):
        customer = get_user_model().objects.create_user('buyer', self.owner.email, 'password-for-buyer')
        Customer.objects.create(user=customer, store=self.store, email=self.owner.email)
        self.assert_login_denied(self.submit_login(self.owner.email, password='password-for-buyer'))
        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)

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
        self.assertContains(admin_page, f'action="{reverse("admin:logout")}"')
        self.assertEqual(admin_page.wsgi_request.user, admin)

    def test_anonymous_dashboard_access_redirects_to_login(self):
        self.assertRedirects(self.client.get(self.dashboard_url), f'{self.login_url}?next={self.dashboard_url}')

    def test_owner_dashboard_lists_only_its_store_even_with_another_membership(self):
        User = get_user_model()
        other_owner = User.objects.create_user('other', 'other@example.test')
        other_merchant = Merchant.objects.create(user=other_owner, status='active')
        operator_store = Store.objects.create(merchant=other_merchant, name='Toko Tim', slug='toko-tim', status='active')
        StoreMember.objects.create(store=operator_store, user=self.owner, role='admin')

        self.assertRedirects(self.submit_login(self.owner.email), self.dashboard_url)
        response = self.client.get(self.dashboard_url, {'store': operator_store.pk, 'role': 'admin'})
        self.assertEqual(response.context['stores'], [self.store])
        self.assertContains(response, self.store.name)
        self.assertNotContains(response, operator_store.name)
        self.assertNotContains(response, 'Pilih toko')
        self.assertEqual(self.client.get(reverse('app:store_dashboard', args=[operator_store.slug])).status_code, 404)
        self.assertFalse(accessible_stores(self.owner).filter(pk=operator_store.pk).exists())

    def test_revoked_membership_is_revalidated_after_login(self):
        self.assertRedirects(self.submit_login(self.operator.email), self.dashboard_url)
        StoreMember.objects.filter(pk=self.membership.pk).update(status='suspended')
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
        self.assertEqual(self.client.get(self.login_url).status_code, 200)

    def test_operator_can_switch_between_stores_managed_by_different_merchants(self):
        User = get_user_model()
        first = User.objects.create_user('first-customer', 'first-store@example.test')
        second = User.objects.create_user('second-customer', 'second-store@example.test')
        other_owner = User.objects.create_user('other-owner', 'other-owner@example.test')
        other_merchant = Merchant.objects.create(user=other_owner, status='active')
        other_store = Store.objects.create(merchant=other_merchant, name='Toko Kedua', slug='toko-kedua', status='active')
        StoreMember.objects.create(store=other_store, user=self.operator, role='customer_support')
        Customer.objects.create(user=first, store=self.store, email=first.email)
        Customer.objects.create(user=second, store=other_store, email=second.email)
        self.client.force_login(self.operator)

        page = self.client.get(reverse('app:store_dashboard', args=[other_store.slug]))
        self.assertEqual(page.context['store'], other_store)
        self.assertContains(page, second.email)
        self.assertNotContains(page, first.email)
        self.assertContains(page, reverse('app:store_dashboard', args=[self.store.slug]))
        self.assertEqual(page.context['metrics'][0]['value'], 1)

    def test_store_dashboard_sections_require_the_expected_role(self):
        customer = get_user_model().objects.create_user('private-customer', 'private-customer@example.test')
        Customer.objects.create(user=customer, store=self.store, email=customer.email)
        invitation = StoreInvitation(store=self.store, email='invite@example.test', role='finance')
        invitation.generate_token()
        invitation.save()
        urls = {name: reverse(f'app:dashboard_{name}', args=[self.store.slug]) for name in ('settings', 'customers')}
        self.client.force_login(self.operator)

        for role, role_label in ROLE_CHOICES:
            with self.subTest(role=role):
                StoreMember.objects.filter(pk=self.membership.pk).update(role=role)
                page = self.client.get(self.dashboard_url)
                self.assertContains(page, role_label)
                can_view_customers = role in ('admin', 'customer_support')
                self.assertEqual(customer.email in page.content.decode(), can_view_customers)
                self.assertEqual(self.client.get(urls['customers']).status_code, 200 if can_view_customers else 403)
                self.assertEqual(self.client.get(urls['settings']).status_code, 200 if role == 'admin' else 403)
                if role == 'admin':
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
        self.assertContains(response, f'<a href="{reverse("app:product_list", args=[self.store.slug])}">Semua Produk</a>', html=True)
        for kind, label in (('category', 'Kategori'), ('tag', 'Tag')):
            url = reverse('app:product_classification', args=[self.store.slug, kind])
            self.assertContains(response, f'<a href="{url}">{label}</a>', html=True)
        self.assertContains(response, '<span class="workspace-nav-pending">Brand</span>', html=True)
        self.assertContains(
            response,
            f'<a href="{reverse("app:dashboard_settings", args=[self.store.slug])}" title="Pengaturan"><i class="ri-settings-3-line" aria-hidden="true"></i> <span class="workspace-nav-label">Pengaturan</span></a>',
            html=True,
        )

    def test_customer_profile_never_exposes_merchant_navigation(self):
        customer = get_user_model().objects.create_user('customer-profile', 'customer-profile@example.test', self.password)
        Customer.objects.create(user=customer, store=self.store, email=customer.email)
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
        other_merchant = Merchant.objects.create(user=other_owner, status='active')
        foreign_store = Store.objects.create(merchant=other_merchant, name='Toko Asing', slug='toko-asing', status='active')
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
            'status': 'suspended',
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
        self.assertEqual(self.store.status, 'active')
        self.assertEqual(self.store.merchant, self.merchant)
        self.assertEqual(self.operator.email, 'operator@example.test')

        StoreMember.objects.filter(pk=self.membership.pk).update(role='finance')
        self.assertEqual(self.client.post(url, {**data, 'name': 'Perubahan ditolak'}).status_code, 403)
        self.store.refresh_from_db()
        self.assertEqual(self.store.name, 'Toko Baru')

    def test_customer_search_and_pagination_stay_scoped_to_selected_store(self):
        User = get_user_model()
        other_owner = User.objects.create_user('other-owner', 'other-owner@example.test')
        other_merchant = Merchant.objects.create(user=other_owner)
        other_store = Store.objects.create(merchant=other_merchant, name='Toko Cadangan', slug='toko-cadangan')
        for number in range(21):
            person = User.objects.create_user(f'client{number}', f'hasil{number}@example.test')
            Customer.objects.create(user=person, store=self.store, email=person.email)
        foreign_person = User.objects.create_user('foreign-client', 'hasil-luar@example.test')
        Customer.objects.create(user=foreign_person, store=other_store, email=foreign_person.email)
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
        self.assertEqual(store.status, 'draft')
        self.assertEqual(store.merchant.status, 'pending')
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
        self.assertEqual(self.register_url, '/merchant/register/')
        self.assertEqual(self.confirm_url, '/merchant/register/verify/')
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
        self.assertEqual(user.merchant.status, 'active')
        self.assertIsNotNone(user.merchant.activated_at)
        self.assertEqual(user.merchant.stores.get().status, 'draft')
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
        merchant = Merchant.objects.create(user=owner, status='active')
        store = Store.objects.create(merchant=merchant, name='Toko Operator', slug='toko-operator', status='active')
        operator = User.objects.create_user('new-operator', 'new-operator@example.test', self.password)
        StoreMember.objects.create(store=store, user=operator, role='finance')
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
        self.assertEqual(user.merchant.status, 'pending')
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

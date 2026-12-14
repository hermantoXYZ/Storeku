from itertools import islice

import django.db.models.deletion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import migrations, models
from django.db.models.functions import Lower, SHA256, Trim
from django.db.models.lookups import Exact


def move_customer_emails(apps, schema_editor):
    alias = schema_editor.connection.alias
    Customer = apps.get_model('app', 'Customer')
    User = apps.get_model(settings.AUTH_USER_MODEL)
    customers = Customer.objects.using(alias).order_by()
    users = User.objects.using(alias)

    if not schema_editor.connection.features.supports_table_check_constraints:
        raise RuntimeError('Database harus mendukung CHECK constraint untuk identitas pelanggan.')

    if customers.values('user_id').annotate(total=models.Count('pk')).filter(total__gt=1).exists():
        raise RuntimeError('Pisahkan akun pelanggan yang masih dipakai di beberapa toko sebelum melanjutkan migrasi.')
    if customers.filter(
        models.Q(user__merchant__isnull=False)
        | models.Q(user__store_memberships__isnull=False)
        | models.Q(user__is_staff=True)
        | models.Q(user__is_superuser=True)
    ).exists():
        raise RuntimeError('Pisahkan akun pelanggan yang masih dipakai untuk mengelola toko atau platform sebelum melanjutkan migrasi.')

    missing = customers.filter(email__isnull=True)
    if missing.annotate(address=Lower(Trim('user__email'))).values('store_id', 'address').annotate(total=models.Count('pk')).filter(total__gt=1).exists():
        raise RuntimeError('Selesaikan email pelanggan yang duplikat dalam toko yang sama sebelum melanjutkan migrasi.')

    rows = missing.values_list('pk', 'user__email').iterator(chunk_size=500)
    while batch := list(islice(rows, 500)):
        pending = []
        for customer_id, address in batch:
            email = address.strip().lower()
            try:
                validate_email(email)
            except ValidationError as error:
                raise RuntimeError('Lengkapi alamat email pelanggan yang kosong atau tidak valid sebelum melanjutkan migrasi.') from error
            if len(email) > 254:
                raise RuntimeError('Periksa alamat email pelanggan yang melebihi batas panjang sebelum melanjutkan migrasi.')
            pending.append(Customer(pk=customer_id, email=email))
        customers.bulk_update(pending, ['email'])

    users.filter(pk__in=customers.values('user_id')).update(email='')


def restore_user_emails(apps, schema_editor):
    alias = schema_editor.connection.alias
    Customer = apps.get_model('app', 'Customer')
    User = apps.get_model(settings.AUTH_USER_MODEL)
    users = User.objects.using(alias)
    rows = Customer.objects.using(alias).values_list('user_id', 'email').iterator(chunk_size=500)
    while batch := list(islice(rows, 500)):
        users.bulk_update([User(pk=user_id, email=email) for user_id, email in batch], ['email'])


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('app', '0010_add_customer_email')]

    operations = [
        migrations.RunPython(move_customer_emails, restore_user_emails, atomic=True),
        migrations.AlterField(model_name='customer', name='email', field=models.EmailField(max_length=254)),
        migrations.AddConstraint(
            model_name='customer',
            constraint=models.CheckConstraint(condition=~models.Q(email=''), name='customer_has_email'),
        ),
        migrations.AddConstraint(
            model_name='customer',
            constraint=models.CheckConstraint(condition=Exact(SHA256('email'), SHA256(Lower(Trim('email')))), name='customer_email_is_normalized'),
        ),
        migrations.AlterField(
            model_name='customer',
            name='user',
            field=models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='customer', to=settings.AUTH_USER_MODEL),
        ),
        migrations.RemoveConstraint(model_name='customer', name='unique_customer_per_store'),
    ]

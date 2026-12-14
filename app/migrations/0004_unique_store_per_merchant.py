from django.db import migrations, models


def check_single_store_per_merchant(apps, schema_editor):
    Store = apps.get_model('app', 'Store')
    duplicate_merchants = (
        Store.objects.using(schema_editor.connection.alias)
        .order_by()
        .values('merchant_id')
        .annotate(store_count=models.Count('pk'))
        .filter(store_count__gt=1)
        .count()
    )
    if duplicate_merchants:
        raise RuntimeError(
            f'Migrasi dihentikan karena {duplicate_merchants} merchant memiliki lebih dari satu toko. '
            'Periksa kelompok toko berdasarkan merchant_id sebelum menjalankan ulang migrasi.'
        )


class Migration(migrations.Migration):
    dependencies = [('app', '0003_alter_userprofile_options')]

    operations = [
        migrations.RunPython(check_single_store_per_merchant, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='store',
            constraint=models.UniqueConstraint(fields=('merchant',), name='unique_store_per_merchant'),
        ),
    ]

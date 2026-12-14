from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('app', '0009_remove_merchant_onboarding_completed')]

    operations = [
        migrations.AddField(
            model_name='customer',
            name='email',
            field=models.EmailField(max_length=254, null=True),
        ),
        migrations.AddConstraint(
            model_name='customer',
            constraint=models.UniqueConstraint(fields=('store', 'email'), name='unique_customer_email_per_store'),
        ),
    ]

"""UC-24: a security alert kind for a capture or cancel the processor refused (choices only)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("security", "0004_shared_cache_table"),
    ]

    operations = [
        migrations.AlterField(
            model_name="securityalert",
            name="kind",
            field=models.CharField(
                choices=[
                    ("staff_locked", "Staff account locked"),
                    ("customer_locked", "Customer account locked"),
                    ("cross_merchant_access", "Repeated cross-merchant access"),
                    ("rate_limit_exceeded", "Repeated rate-limit violations"),
                    ("integrity_mismatch", "Integrity check found changed records"),
                    ("key_age", "Encryption key due for rotation"),
                    ("self_check_failed", "Card data self-check failed"),
                    ("processor_disagreed", "Processor refused a capture or cancel"),
                ],
                max_length=32,
            ),
        ),
    ]

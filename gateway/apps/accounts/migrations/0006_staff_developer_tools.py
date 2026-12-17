# v2 small-merchant revision (17 Dec 2026): the simple seller view.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_backup_codes"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffaccount",
            name="developer_tools",
            field=models.BooleanField(blank=True, null=True),
        ),
    ]

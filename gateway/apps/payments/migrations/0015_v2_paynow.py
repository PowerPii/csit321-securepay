# v2 simulated PayNow (docs/v2/PAYNOW.md)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0014_payment_age_check"),
    ]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="payment_method",
            field=models.CharField(choices=[("card", "card"), ("paynow", "paynow")],
                                   default="card", max_length=8),
        ),
        migrations.AddField(
            model_name="payment",
            name="paynow_request_id",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="payment",
            name="paynow_returned_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

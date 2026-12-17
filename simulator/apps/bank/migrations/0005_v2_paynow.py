# v2 simulated PayNow (docs/v2/PAYNOW.md)

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("bank", "0004_v2_birth_date"),
    ]

    operations = [
        migrations.AlterField(
            model_name="banktransaction",
            name="kind",
            field=models.CharField(
                choices=[
                    ("payout", "Payout"),
                    ("deposit", "Deposit"),
                    ("card_payment", "Card Payment"),
                    ("card_refund", "Card Refund"),
                    ("dispute_credit", "Dispute Credit"),
                    ("dispute_reversal", "Dispute Reversal"),
                    ("paynow_payment", "Paynow Payment"),
                    ("paynow_refund", "Paynow Refund"),
                ],
                max_length=16,
            ),
        ),
        migrations.CreateModel(
            name="PayNowRequest",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("request_id", models.CharField(max_length=32, unique=True)),
                ("payment_id", models.CharField(max_length=32)),
                ("merchant_id", models.CharField(max_length=32)),
                ("merchant_name", models.CharField(max_length=120)),
                ("reference", models.CharField(max_length=16)),
                ("amount", models.BigIntegerField()),
                ("livemode", models.BooleanField(default=False)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("paid", "Paid"),
                            ("cancelled", "Cancelled"),
                            ("expired", "Expired"),
                        ],
                        default="open",
                        max_length=12,
                    ),
                ),
                ("expires_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
                (
                    "operation_id",
                    models.CharField(blank=True, max_length=32, null=True, unique=True),
                ),
                ("refunded_amount", models.BigIntegerField(default=0)),
                (
                    "debit",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="paynow_request",
                        to="bank.banktransaction",
                    ),
                ),
                (
                    "payer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="paynow_payments",
                        to="bank.bankaccount",
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "-id"],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("status__in", ["open", "paid"])),
                        fields=("payment_id",),
                        name="bank_paynow_one_live_per_payment",
                    )
                ],
            },
        ),
    ]

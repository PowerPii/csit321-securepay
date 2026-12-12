"""v2 ZK age proofs (docs/v2/ZK-AGE.md): an M18 game, so the demo can show an age check."""
from django.db import migrations, models


def seed(apps, schema_editor):
    Product = apps.get_model("shop", "Product")
    Product.objects.update_or_create(sku="GAME-M18", defaults={
        "name": "Night Circuit (M18 game code)", "price_cents": 6990, "position": 12,
        "category": "computing", "art": "game", "badge": "M18", "minimum_age": 18,
        "blurb": "Open-world stealth game for PC. Rated M18.",
        "description": "Sneak through a neon city that never sleeps. A digital code for PC, "
                       "sent by email. Rated M18 by IMDA: you prove you are 18 or over at "
                       "checkout, through your bank.",
        "details": "Digital download code for PC\nRated M18 (IMDA)\nSingle player, about 30 "
                   "hours\nCode sent by email after payment"})


def unseed(apps, schema_editor):
    apps.get_model("shop", "Product").objects.filter(sku="GAME-M18").delete()


class Migration(migrations.Migration):
    dependencies = [("shop", "0005_volt_catalogue")]
    operations = [
        migrations.AddField(model_name="product", name="minimum_age",
                            field=models.PositiveSmallIntegerField(blank=True, null=True)),
        migrations.RunPython(seed, unseed),
    ]

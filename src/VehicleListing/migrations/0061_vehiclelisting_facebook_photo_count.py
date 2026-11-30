# Photos the extension attached to the Facebook listing at publish time, for
# the daily Gumtree ⇄ Facebook ad-by-ad comparison
# (team_alerts/listing_comparison_monitor.py).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('VehicleListing', '0060_publishfailure'),
    ]

    operations = [
        migrations.AddField(
            model_name='vehiclelisting',
            name='facebook_photo_count',
            field=models.IntegerField(blank=True, null=True),
        ),
    ]

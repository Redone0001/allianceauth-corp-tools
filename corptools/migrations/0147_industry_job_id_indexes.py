from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("corptools", "0146_character_tracking_initial_location"),
    ]

    operations = [
        migrations.AlterField(
            model_name="characterindustryjob",
            name="job_id",
            field=models.IntegerField(db_index=True),
        ),
        migrations.AlterField(
            model_name="corporationindustryjob",
            name="job_id",
            field=models.IntegerField(db_index=True),
        ),
    ]

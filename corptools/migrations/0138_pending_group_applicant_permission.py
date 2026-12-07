from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("corptools", "0137_character_groups")]

    operations = [
        migrations.AlterModelOptions(
            name="characteraudit",
            options={
                "permissions": (
                    ("corp_hr", "Can access other character's data for own corp."),
                    ("alliance_hr", "Can access other character's data for own alliance."),
                    ("state_hr", "Can access other character's data for own state."),
                    ("guest_hr", "Can access guest users's data for HR purposes."),
                    ("global_hr", "Can access other character's data for characters in any corp/alliance/state."),
                    ("view_pending_group_applicants", "Can view pending join applicants for groups they lead."),
                ),
            },
        ),
    ]

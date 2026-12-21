from django.db import migrations


APPLICANT_NAME = "Can view audits for pending applicants to groups they lead."


def applicant_permission(apps, schema_editor):
    # Django creates missing permissions after migration but doesn't rename existing ones.
    return apps.get_model("auth", "Permission").objects.using(schema_editor.connection.alias).filter(
        content_type__app_label="corptools",
        content_type__model="characteraudit",
        codename="view_pending_group_applicants",
    )


def rename_applicant_permission(apps, schema_editor):
    applicant_permission(apps, schema_editor).update(name=APPLICANT_NAME)


def restore_applicant_permission(apps, schema_editor):
    applicant_permission(apps, schema_editor).update(name="Can view pending join applicants for groups they lead.")


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("corptools", "0147_industry_job_id_indexes"),
    ]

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
                    ("view_pending_group_applicants", APPLICANT_NAME),
                    ("view_group_member_audits", "Can view audits for members of groups they lead."),
                ),
            },
        ),
        migrations.RunPython(rename_applicant_permission, restore_applicant_permission),
    ]

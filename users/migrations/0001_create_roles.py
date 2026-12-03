from django.db import migrations


ROLE_NAMES = ("admin", "editor", "viewer")


def create_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    database = schema_editor.connection.alias
    for name in ROLE_NAMES:
        Group.objects.using(database).get_or_create(name=name)


def remove_empty_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    database = schema_editor.connection.alias
    Group.objects.using(database).filter(name__in=ROLE_NAMES, user__isnull=True).delete()


class Migration(migrations.Migration):
    initial = True

    dependencies = [("auth", "0012_alter_user_first_name_max_length")]

    operations = [migrations.RunPython(create_roles, remove_empty_roles)]

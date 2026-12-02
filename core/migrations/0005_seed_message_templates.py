from django.db import migrations


def seed(apps, schema_editor):
    from booking.services.message_defaults import DEFAULTS

    MessageTemplate = apps.get_model("core", "MessageTemplate")
    for (key, channel, country, language), fields in DEFAULTS.items():
        MessageTemplate.objects.get_or_create(
            key=key, channel=channel, country=country, language=language, defaults=fields
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0004_company_profile_message_template")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

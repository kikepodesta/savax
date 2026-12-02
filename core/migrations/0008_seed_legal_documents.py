import hashlib

from django.db import migrations


def seed(apps, schema_editor):
    from core.legal_seed import DOCUMENTS
    from core.sanitize import clean_legal_html

    LegalDocument = apps.get_model("core", "LegalDocument")
    for kind, country, language, title, raw in DOCUMENTS:
        body = clean_legal_html(raw)
        LegalDocument.objects.get_or_create(
            kind=kind,
            country=country,
            language=language,
            version="1.0",
            defaults={
                "title": title,
                "body": body,
                "content_hash": hashlib.sha256(f"{title}\n{body}".encode()).hexdigest(),
            },
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0007_legal_document")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

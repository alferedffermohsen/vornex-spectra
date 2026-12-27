from collections import Counter, defaultdict
from decimal import Decimal

from django.db import migrations, models


REMOVED_MODELS = ("outreachdraft", "prospect", "prospectevidence", "prospectfinding", "prospectinsight", "prospectinsightsuggestionrun", "prospectinsightsuggestionreview", "prospectinteraction", "prospectoutcome", "strategymemory")


def transfer_personal_context(apps, schema_editor):
    alias = schema_editor.connection.alias
    Profile = apps.get_model("core", "OwnerProfile")
    Memory = apps.get_model("core", "StrategyMemory")
    Prospect = apps.get_model("core", "Prospect")
    Outcome = apps.get_model("core", "ProspectOutcome")
    notes = defaultdict(list)
    for item in Memory.objects.using(alias).exclude(owner_id=None).order_by("created_at", "pk"):
        parts = [item.title]
        if item.approach:
            parts.append(f"روش: {item.approach}")
        if item.lesson:
            parts.append(f"یادگیری: {item.lesson}")
        if item.evidence_notes:
            parts.append(f"شواهد: {item.evidence_notes}")
        if item.channel:
            parts.append(f"کانال: {item.channel}")
        if item.source_label:
            parts.append(f"منبع: {item.source_label}")
        if item.audience:
            parts.append(f"مخاطب: {item.audience}")
        if item.state == "retired":
            parts.append("وضعیت پیشین: بایگانی‌شده")
        note = " | ".join(parts).strip()[:4000]
        if note:
            notes[item.owner_id].append(note)
    owners = dict(Prospect.objects.using(alias).exclude(owner_id=None).values_list("pk", "owner_id"))
    latest = {}
    for outcome in Outcome.objects.using(alias).order_by("occurred_at", "pk"):
        if outcome.prospect_id in owners:
            latest[outcome.prospect_id] = outcome
    counts, totals = defaultdict(Counter), defaultdict(dict)
    for prospect_id, outcome in latest.items():
        owner = owners[prospect_id]
        counts[owner][outcome.result] += 1
        if outcome.result == "won" and outcome.value_amount is not None:
            currency = outcome.currency or "USD"
            totals[owner][currency] = totals[owner].get(currency, Decimal("0")) + outcome.value_amount
    labels = {"won": "موفق", "lost": "ناموفق", "no_response": "بدون پاسخ", "not_fit": "نامتناسب"}
    for owner, values in counts.items():
        summary = "خلاصه نتایج پیشین: " + "، ".join(f"{labels.get(key, key)}: {count}" for key, count in sorted(values.items()))
        if totals.get(owner):
            summary += "؛ مجموع ارزش ثبت‌شده: " + "، ".join(f"{amount} {currency}" for currency, amount in sorted(totals[owner].items()))
        notes[owner].append(summary)
    for owner, items in notes.items():
        profile, _ = Profile.objects.using(alias).get_or_create(owner_id=owner)
        existing = profile.personal_notes if isinstance(profile.personal_notes, list) else []
        combined = list(dict.fromkeys([*existing, *items]))
        if combined != existing:
            profile.personal_notes = combined
            profile.save(using=alias, update_fields=["personal_notes", "updated_at"])


def remove_content_types(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    ContentType.objects.using(schema_editor.connection.alias).filter(app_label="core", model__in=REMOVED_MODELS).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0021_ai_operation_and_audit_cancellation")]

    operations = [
        migrations.AddField(model_name="ownerprofile", name="about", field=models.TextField(blank=True, default="", max_length=4000)),
        migrations.AddField(model_name="ownerprofile", name="display_name", field=models.CharField(blank=True, default="", max_length=100)),
        migrations.AddField(model_name="ownerprofile", name="goals", field=models.TextField(blank=True, default="", max_length=4000)),
        migrations.AddField(model_name="ownerprofile", name="memory_enabled", field=models.BooleanField(default=True)),
        migrations.AddField(model_name="ownerprofile", name="personal_notes", field=models.JSONField(blank=True, default=list)),
        migrations.AddField(model_name="ownerprofile", name="preferences", field=models.TextField(blank=True, default="", max_length=4000)),
        migrations.RunPython(transfer_personal_context, migrations.RunPython.noop),
        migrations.RemoveField(model_name="websiteaudit", name="prospect"),
        migrations.DeleteModel(name="ProspectInsightSuggestionReview"),
        migrations.DeleteModel(name="ProspectInsightSuggestionRun"),
        migrations.DeleteModel(name="ProspectInsight"),
        migrations.DeleteModel(name="ProspectFinding"),
        migrations.DeleteModel(name="ProspectEvidence"),
        migrations.DeleteModel(name="ProspectInteraction"),
        migrations.DeleteModel(name="ProspectOutcome"),
        migrations.DeleteModel(name="OutreachDraft"),
        migrations.DeleteModel(name="Prospect"),
        migrations.DeleteModel(name="StrategyMemory"),
        migrations.RunPython(remove_content_types, migrations.RunPython.noop),
    ]

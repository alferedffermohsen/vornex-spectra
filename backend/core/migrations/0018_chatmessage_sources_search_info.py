from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0017_conversation_is_pinned")]

    operations = [
        migrations.AddField(
            model_name="chatmessage", name="sources", field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="chatmessage", name="search_info", field=models.JSONField(blank=True, default=dict),
        ),
    ]

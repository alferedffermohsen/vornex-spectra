from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0019_chatmessage_thinking_mode")]

    operations = [
        migrations.AddField(
            model_name="chatmessage",
            name="artifacts",
            field=models.JSONField(blank=True, default=list),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0018_chatmessage_sources_search_info")]

    operations = [
        migrations.AddField(
            model_name="chatmessage",
            name="thinking_mode",
            field=models.BooleanField(default=False),
        ),
    ]

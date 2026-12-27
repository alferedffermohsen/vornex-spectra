import uuid

from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver


def conversation_upload_path(instance, filename):
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    return f"conversations/{instance.message.conversation_id}/{uuid.uuid4().hex}.{suffix}"


class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="spectra_conversations")
    title = models.CharField(max_length=180, default="New conversation")
    selected_model = models.CharField(max_length=100, default="gemini-3.8-flash")
    is_pinned = models.BooleanField(default=False)
    context_summary = models.TextField(blank=True, default="")
    summary_message_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title


class ChatMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=12, choices=Role.choices)
    content = models.TextField()
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=100, blank=True)
    usage = models.JSONField(default=dict, blank=True)
    attachments = models.JSONField(default=list, blank=True)
    sources = models.JSONField(default=list, blank=True)
    search_info = models.JSONField(default=dict, blank=True)
    thinking_mode = models.BooleanField(default=False)
    artifacts = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class AIOperation(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="spectra_ai_operations")
    cancelled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class ChatAttachment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.ForeignKey(ChatMessage, on_delete=models.CASCADE, related_name="stored_attachments")
    file = models.FileField(upload_to=conversation_upload_path)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120)
    size = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class WebsiteAudit(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="spectra_website_audits")
    submitted_url = models.URLField(max_length=1000)
    final_url = models.URLField(max_length=1000, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RUNNING, db_index=True)
    progress = models.JSONField(default=dict, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    page_title = models.CharField(max_length=300, blank=True)
    screenshot = models.FileField(upload_to="website_audits/", blank=True)
    mobile_screenshot = models.FileField(upload_to="website_audits/mobile/", blank=True, default="")
    result = models.JSONField(default=dict, blank=True)
    error_code = models.CharField(max_length=60, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.submitted_url


@receiver(post_delete, sender=ChatAttachment)
def delete_attachment_file(sender, instance, **kwargs):
    if instance.file:
        instance.file.delete(save=False)


@receiver(post_delete, sender=WebsiteAudit)
def delete_website_audit_screenshot(sender, instance, **kwargs):
    for field in (instance.screenshot, instance.mobile_screenshot):
        if not field:
            continue
        try:
            field.delete(save=False)
        except OSError:
            import logging
            logging.getLogger(__name__).warning("Could not remove website audit screenshot %s", field.name)


def owner_profile_services_default():
    return ["Company and personal websites", "Full-stack web applications (Django + React)", "E-commerce websites and online stores", "Custom admin panels and business dashboards", "Debugging and bug fixing", "Website maintenance and technical support", "Performance optimization", "Responsive and mobile UI improvements", "UI/UX refinement and frontend implementation", "REST API development and third-party integrations", "Technical SEO improvements", "Deployment and production configuration"]


def owner_profile_markets_default():
    return ["International clients"]


def owner_profile_stack_default():
    return ["HTML", "CSS", "JavaScript", "Python", "Django", "Django REST Framework", "React", "TypeScript", "PostgreSQL", "REST APIs", "Playwright", "Git"]


class OwnerProfile(models.Model):
    """Private owner-approved context shared with the assistant across conversations."""

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="spectra_owner_profile")
    display_name = models.CharField(max_length=100, blank=True, default="")
    about = models.TextField(blank=True, default="", max_length=4000)
    goals = models.TextField(blank=True, default="", max_length=4000)
    preferences = models.TextField(blank=True, default="", max_length=4000)
    personal_notes = models.JSONField(default=list, blank=True)
    memory_enabled = models.BooleanField(default=True)
    brand_name = models.CharField(max_length=100, default="VORNEX")
    services = models.JSONField(default=owner_profile_services_default, blank=True)
    technical_stack = models.JSONField(default=owner_profile_stack_default, blank=True)
    preferred_work = models.JSONField(default=list, blank=True)
    target_markets = models.JSONField(default=owner_profile_markets_default, blank=True)
    positioning = models.TextField(blank=True, max_length=2000)
    outreach_language = models.CharField(max_length=8, default="en")
    translation_language = models.CharField(max_length=8, default="fa")
    communication_style = models.CharField(max_length=120, default="Professional, concise, specific, evidence-based")
    do_not_claim = models.JSONField(default=list, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    @property
    def is_confirmed(self):
        return self.confirmed_at is not None

    def __str__(self):
        return f"{self.brand_name} owner profile"

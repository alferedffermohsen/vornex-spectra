import uuid
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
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
    prospect = models.ForeignKey("Prospect", null=True, blank=True, on_delete=models.SET_NULL, related_name="website_audits")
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


class Prospect(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "New"
        RESEARCHING = "researching", "Researching"
        QUALIFIED = "qualified", "Qualified"
        CONTACTED = "contacted", "Contacted"
        REPLIED = "replied", "Replied"
        PROPOSAL = "proposal", "Proposal"
        WON = "won", "Won"
        LOST = "lost", "Lost"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="spectra_prospects")
    company_name = models.CharField(max_length=200)
    website = models.URLField(max_length=500, blank=True)
    domain = models.CharField(max_length=255, blank=True, db_index=True)
    contact_name = models.CharField(max_length=180, blank=True)
    contact_role = models.CharField(max_length=180, blank=True)
    linkedin_url = models.URLField(max_length=500, blank=True)
    source_url = models.URLField(max_length=500, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    opportunity_score = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(100)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.company_name


class ProspectEvidence(models.Model):
    class Kind(models.TextChoices):
        WEBSITE = "website", "Website"
        PUBLIC_PROFILE = "public_profile", "Public profile"
        USER_NOTE = "user_note", "User note"
        DOCUMENT = "document", "Document"
        SCREENSHOT = "screenshot", "Screenshot"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="evidence")
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.OTHER)
    source_url = models.URLField(max_length=1000, blank=True)
    title = models.CharField(max_length=240)
    content = models.TextField(blank=True)
    observed_at = models.DateTimeField(null=True, blank=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, default=0.5, validators=[MinValueValidator(0), MaxValueValidator(1)])
    verified = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ProspectFinding(models.Model):
    class Severity(models.TextChoices):
        INFO = "info", "Info"
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class State(models.TextChoices):
        OBSERVED = "observed", "Observed"
        VERIFIED = "verified", "Verified"
        HYPOTHESIS = "hypothesis", "Hypothesis"
        DISPUTED = "disputed", "Disputed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="findings")
    evidence = models.ForeignKey(ProspectEvidence, null=True, blank=True, on_delete=models.SET_NULL, related_name="findings")
    category = models.CharField(max_length=60)
    severity = models.CharField(max_length=12, choices=Severity.choices, default=Severity.INFO)
    state = models.CharField(max_length=16, choices=State.choices, default=State.OBSERVED)
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True)
    business_impact = models.TextField(blank=True)
    recommendation = models.TextField(blank=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, default=0.5, validators=[MinValueValidator(0), MaxValueValidator(1)])
    created_at = models.DateTimeField(auto_now_add=True)


class ProspectInsight(models.Model):
    class Category(models.TextChoices):
        BUSINESS_MODEL = "business_model", "Business model"
        INDUSTRY = "industry", "Industry"
        PRODUCTS_SERVICES = "products_services", "Products and services"
        TARGET_MARKET = "target_market", "Target market"
        GEOGRAPHY = "geography", "Geography"
        COMPANY_SIZE = "company_size", "Company size"
        TECHNOLOGY = "technology", "Technology"
        DIFFERENTIATOR = "differentiator", "Differentiator"
        OTHER = "other", "Other"

    class State(models.TextChoices):
        OBSERVED = "observed", "Observed"
        VERIFIED = "verified", "Verified"
        HYPOTHESIS = "hypothesis", "Hypothesis"
        DISPUTED = "disputed", "Disputed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="insights")
    evidence = models.ForeignKey(ProspectEvidence, on_delete=models.CASCADE, related_name="insights")
    category = models.CharField(max_length=32, choices=Category.choices)
    state = models.CharField(max_length=16, choices=State.choices, default=State.OBSERVED)
    title = models.CharField(max_length=240)
    content = models.TextField(blank=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, default=0.5, validators=[MinValueValidator(0), MaxValueValidator(1)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def clean(self):
        super().clean()
        if self.evidence_id and self.prospect_id and self.evidence.prospect_id != self.prospect_id:
            raise ValidationError({"evidence": "Evidence must belong to the same prospect."})
        if self.state == self.State.VERIFIED and self.evidence_id and not self.evidence.verified:
            raise ValidationError({"state": "Verified insights require evidence marked as verified."})



class OutreachDraft(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        SENT = "sent", "Sent"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="outreach_drafts")
    channel = models.CharField(max_length=40, default="linkedin")
    language = models.CharField(max_length=12, default="en")
    subject = models.CharField(max_length=240, blank=True)
    body = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ProspectInteraction(models.Model):
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="interactions")
    channel = models.CharField(max_length=40, default="linkedin")
    direction = models.CharField(max_length=12, choices=[("inbound", "Inbound"), ("outbound", "Outbound")])
    content = models.TextField(blank=True)
    occurred_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)


class ProspectOutcome(models.Model):
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="outcomes")
    result = models.CharField(max_length=20, choices=[("won", "Won"), ("lost", "Lost"), ("no_response", "No response"), ("not_fit", "Not a fit")])
    value_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=8, default="USD")
    notes = models.TextField(blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)


class ProspectInsightSuggestionRun(models.Model):
    """Privacy-minimal quality telemetry for one owner-triggered extraction run."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="insight_suggestion_runs")
    evidence_count = models.PositiveSmallIntegerField(default=0)
    provider = models.CharField(max_length=40)
    model = models.CharField(max_length=120)
    duration_ms = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)
    candidate_count = models.PositiveSmallIntegerField(default=0)
    grounded_count = models.PositiveSmallIntegerField(default=0)
    quote_grounded_count = models.PositiveSmallIntegerField(default=0)
    rejected_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ProspectInsightSuggestionReview(models.Model):
    class Decision(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(ProspectInsightSuggestionRun, on_delete=models.CASCADE, related_name="reviews")
    evidence = models.ForeignKey(ProspectEvidence, on_delete=models.CASCADE, related_name="suggestion_reviews")
    fingerprint = models.CharField(max_length=64)
    decision = models.CharField(max_length=12, choices=Decision.choices, default=Decision.PENDING)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["run", "fingerprint"], name="unique_suggestion_review_per_run")
        ]

    def clean(self):
        super().clean()
        if self.run_id and self.evidence_id and self.run.prospect_id != self.evidence.prospect_id:
            raise ValidationError({"evidence": "Suggestion evidence must belong to the run's prospect."})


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
            # The report must still disappear when storage is unavailable or the
            # screenshot has already been removed externally.
            import logging
            logging.getLogger(__name__).warning("Could not remove website audit screenshot %s", field.name)



class StrategyMemory(models.Model):
    """Owner-editable lessons about lead sources and outreach approaches."""

    class Kind(models.TextChoices):
        LEAD_SOURCE = "lead_source", "Lead source"
        OUTREACH = "outreach", "Outreach approach"
        QUALIFICATION = "qualification", "Qualification"
        POSITIONING = "positioning", "Positioning"

    class State(models.TextChoices):
        ACTIVE = "active", "Active"
        RETIRED = "retired", "Retired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="spectra_strategy_memories")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    title = models.CharField(max_length=180)
    channel = models.CharField(max_length=40, blank=True)
    source_label = models.CharField(max_length=160, blank=True)
    audience = models.CharField(max_length=160, blank=True)
    approach = models.TextField(blank=True)
    lesson = models.TextField(blank=True)
    evidence_notes = models.TextField(blank=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, default=0.5, validators=[MinValueValidator(0), MaxValueValidator(1)])
    state = models.CharField(max_length=12, choices=State.choices, default=State.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title
def owner_profile_services_default():
    return ['Company and personal websites', 'Full-stack web applications (Django + React)', 'E-commerce websites and online stores', 'Custom admin panels and business dashboards', 'Debugging and bug fixing', 'Website maintenance and technical support', 'Performance optimization', 'Responsive and mobile UI improvements', 'UI/UX refinement and frontend implementation', 'REST API development and third-party integrations', 'Technical SEO improvements', 'Deployment and production configuration']


def owner_profile_markets_default():
    return ["International clients"]


def owner_profile_stack_default():
    return ['HTML', 'CSS', 'JavaScript', 'Python', 'Django', 'Django REST Framework', 'React', 'TypeScript', 'PostgreSQL', 'REST APIs', 'Playwright', 'Git']


class OwnerProfile(models.Model):
    """Owner-confirmed VORNEX business context for future assisted workflows."""

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="spectra_owner_profile",
    )
    brand_name = models.CharField(max_length=100, default="VORNEX")
    services = models.JSONField(default=owner_profile_services_default, blank=True)
    technical_stack = models.JSONField(default=owner_profile_stack_default, blank=True)
    preferred_work = models.JSONField(default=list, blank=True)
    target_markets = models.JSONField(default=owner_profile_markets_default, blank=True)
    positioning = models.TextField(blank=True, max_length=2000)
    outreach_language = models.CharField(max_length=8, default="en")
    translation_language = models.CharField(max_length=8, default="fa")
    communication_style = models.CharField(
        max_length=120,
        default="Professional, concise, specific, evidence-based",
    )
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

from django.contrib import admin

from .models import ChatAttachment, ChatMessage, Conversation, OwnerProfile, WebsiteAudit


class ChatMessageInline(admin.TabularInline):
    model = ChatMessage
    extra = 0
    readonly_fields = ("role", "content", "provider", "model", "created_at")
    can_delete = False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "selected_model", "updated_at")
    search_fields = ("title",)
    inlines = (ChatMessageInline,)


admin.site.register(ChatAttachment)
admin.site.register(WebsiteAudit)
admin.site.register(OwnerProfile)

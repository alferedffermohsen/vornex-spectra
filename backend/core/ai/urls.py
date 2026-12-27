from django.urls import path
from .views import ai_status, ai_capabilities, ai_chat, conversations, conversation_detail, conversation_file, ai_models, ai_chat_stream, ai_search, conversation_from_audit, ai_cancel_operation
urlpatterns=[
    path("status/",ai_status,name="ai-status"),
    path("capabilities/",ai_capabilities,name="ai-capabilities"),
    path("models/",ai_models,name="ai-models"),
    path("search/",ai_search,name="ai-search"),
    path("chat/",ai_chat,name="ai-chat"),
    path("chat/stream/",ai_chat_stream,name="ai-chat-stream"),
    path("operations/<uuid:operation_id>/cancel/",ai_cancel_operation,name="ai-cancel-operation"),
    path("conversations/",conversations,name="ai-conversations"),
    path("conversations/from-audit/",conversation_from_audit,name="ai-conversation-from-audit"),
    path("conversations/<uuid:conversation_id>/",conversation_detail,name="ai-conversation-detail"),
    path("conversations/<uuid:conversation_id>/files/<uuid:attachment_id>/",conversation_file,name="ai-conversation-file"),
]

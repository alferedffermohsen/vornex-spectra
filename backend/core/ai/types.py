from dataclasses import dataclass, field
from typing import Any
@dataclass(frozen=True)
class Attachment:
    name: str
    mime_type: str
    data: bytes
@dataclass
class AIRequest:
    prompt: str
    system_instruction: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    task: str = "general"
    metadata: dict[str, Any] = field(default_factory=dict)
    model: str | None = None
    thinking_mode: bool = False
@dataclass
class AIResponse:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    request_id: str | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)

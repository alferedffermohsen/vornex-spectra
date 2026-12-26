from .router import AIRouter
from .types import AIRequest
def generate_text(prompt,*,system_instruction="",attachments=None,task="general",model=None,thinking_mode=False):
    return AIRouter().generate(AIRequest(prompt=prompt,system_instruction=system_instruction,attachments=attachments or [],task=task,model=model,thinking_mode=thinking_mode))

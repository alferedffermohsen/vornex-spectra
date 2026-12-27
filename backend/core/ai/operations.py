import time
import uuid

from core.models import AIOperation


class OperationCancelled(Exception):
    pass


def operation_id(value):
    if not value:
        return None
    try:
        parsed = uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid_operation_id") from None
    return parsed


def owner_for(request):
    return request.user if request.user.is_authenticated else None


def register_operation(value, owner):
    if not value:
        return None
    parsed = operation_id(value)
    operation, _ = AIOperation.objects.get_or_create(id=parsed, defaults={"owner": owner})
    if operation.owner_id != (owner.id if owner else None):
        raise ValueError("operation_not_found")
    return parsed


def cancel_operation(value, owner):
    parsed = operation_id(value)
    if not parsed:
        return False
    operation, _ = AIOperation.objects.get_or_create(id=parsed, defaults={"owner": owner})
    if operation.owner_id != (owner.id if owner else None):
        return False
    if not operation.cancelled:
        AIOperation.objects.filter(id=parsed, owner=owner, cancelled=False).update(cancelled=True)
    return True


class OperationControl:
    """Cooperative cancellation shared across Django threads/workers."""

    def __init__(self, value, owner):
        self.id = operation_id(value)
        self.owner = owner
        self.last_checked = 0
        self.cancelled = False

    def check(self, force=False):
        if not self.id:
            return False
        now = time.monotonic()
        if force or not self.last_checked or now - self.last_checked >= 0.25:
            self.cancelled = AIOperation.objects.filter(id=self.id, owner=self.owner, cancelled=True).exists()
            self.last_checked = now
        return self.cancelled

    def raise_if_cancelled(self, force=False):
        if self.check(force):
            raise OperationCancelled()

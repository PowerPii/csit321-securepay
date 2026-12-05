"""Notes that staff record on a review, kept in the audit log (append-only, database-enforced,
so every earlier note stays). Used for escalated operations (UC-42), integrity and self-check
runs (UC-40, UC-46) and earlier fraud findings (UC-49).

    clean_note(body, param) -> str           400 if missing or too long
    notes(action, **match) -> [{...}]        newest first, with the staff member's name
"""
from apps.accounts.models import StaffAccount
from apps.audit.models import AuditEvent
from apps.common.errors import invalid
from apps.common.timefmt import rfc3339

MAX_NOTE = 1000


def clean_note(body: dict, param: str = "note", required_message: str = "Write a note.") -> str:
    value = body.get(param)
    if not isinstance(value, str) or not value.strip():
        raise invalid("note_required", required_message, param=param)
    if len(value) > MAX_NOTE:
        raise invalid("invalid_field", f"Keep the note to {MAX_NOTE} characters.", param=param)
    return value.strip()


def notes(action: str, *, target_type: str, target_id: str, details: dict | None = None,
          limit: int = 50) -> list[dict]:
    rows = AuditEvent.objects.filter(action=action, target_type=target_type, target_id=target_id)
    for key, value in (details or {}).items():
        rows = rows.filter(**{f"details__{key}": value})
    rows = list(rows.order_by("-occurred_at", "-pk")[:limit])
    names = {s.public_id: s.display_name for s in StaffAccount.objects.select_related("user")
             .filter(public_id__in={r.actor_id for r in rows})}
    return [{**{k: v for k, v in r.details.items() if k not in ("case_id", "operation_id")},
             "by": names.get(r.actor_id, r.actor_id or "system"), "at": rfc3339(r.occurred_at)}
            for r in rows]

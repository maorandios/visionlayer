"""Product event lifecycle: NEW → IN_PROGRESS → RESOLVED (+ reopen).

Legacy ``acknowledged`` is preserved as a historical label and is never treated as
confirmation that a security threat occurred. New operator workflows use
``in_progress`` / ``resolved`` with an explicit resolution disposition.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import Event, EventActivity, User
from app.core.deps import CurrentUser
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationAppError
from app.core.ids import new_id

# Product states (API values — lowercase snake).
STATE_NEW = "new"
STATE_IN_PROGRESS = "in_progress"
STATE_RESOLVED = "resolved"
PRODUCT_STATES = frozenset({STATE_NEW, STATE_IN_PROGRESS, STATE_RESOLVED})

# Legacy states retained in DB / responses; not part of the forward workflow.
LEGACY_ACKNOWLEDGED = "acknowledged"
LEGACY_STATES = frozenset({LEGACY_ACKNOWLEDGED})

DISPOSITION_CONFIRMED = "confirmed_security_event"
DISPOSITION_FALSE_ALARM = "false_alarm"
DISPOSITION_AUTHORIZED = "authorized_activity"
DISPOSITION_INCONCLUSIVE = "inconclusive"
DISPOSITIONS = frozenset(
    {
        DISPOSITION_CONFIRMED,
        DISPOSITION_FALSE_ALARM,
        DISPOSITION_AUTHORIZED,
        DISPOSITION_INCONCLUSIVE,
    }
)

DISPOSITION_HE = {
    DISPOSITION_CONFIRMED: "אירוע אבטחה אמיתי",
    DISPOSITION_FALSE_ALARM: "התראת שווא",
    DISPOSITION_AUTHORIZED: "פעילות תקינה ומורשית",
    DISPOSITION_INCONCLUSIVE: "לא ניתן לקבוע",
}

STATE_HE = {
    STATE_NEW: "חדש",
    STATE_IN_PROGRESS: "בטיפול",
    STATE_RESOLVED: "סגור",
    LEGACY_ACKNOWLEDGED: "אושר (מסמך ישן)",
}

# Roles that may assign/reassign others and reopen.
ASSIGN_ROLES = frozenset({"admin", "supervisor"})
REOPEN_ROLES = frozenset({"admin", "supervisor"})


def can_assign(user: CurrentUser) -> bool:
    return user.role in ASSIGN_ROLES


def can_reopen(user: CurrentUser) -> bool:
    return user.role in REOPEN_ROLES


def normalize_list_state(state: str | None) -> str | None:
    """Map query aliases; keep legacy ``acknowledged`` filterable as-is."""
    if state is None:
        return None
    s = state.strip().lower()
    aliases = {
        "חדש": STATE_NEW,
        "בטיפול": STATE_IN_PROGRESS,
        "סגור": STATE_RESOLVED,
        "in-progress": STATE_IN_PROGRESS,
    }
    return aliases.get(s, s)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _activity(
    *,
    event_id: str,
    actor: CurrentUser | None,
    action: str,
    previous: dict[str, Any] | None = None,
    new: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> EventActivity:
    return EventActivity(
        id=new_id("eact"),
        event_id=event_id,
        actor_user_id=actor.id if actor else None,
        actor_username=actor.username if actor else None,
        actor_origin="user" if actor else "system",
        action=action,
        previous_json=previous or {},
        new_json=new or {},
        metadata_json=metadata or {},
        created_at=_utcnow(),
    )


class EventLifecycleService:
    """Atomic state transitions + append-only activity log."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_event(self, event_id: str, *, for_update: bool = False) -> Event:
        if for_update:
            result = await self.session.execute(
                select(Event).where(Event.id == event_id).with_for_update()
            )
            event = result.scalar_one_or_none()
        else:
            event = await self.session.get(Event, event_id)
        if event is None:
            raise NotFoundError("אירוע לא נמצא")
        return event

    async def claim(self, event_id: str, actor: CurrentUser, *, expected_revision: int | None = None) -> Event:
        event = await self.get_event(event_id, for_update=True)
        self._check_revision(event, expected_revision)
        if event.state == STATE_RESOLVED:
            raise ConflictError("לא ניתן לתפוס אירוע סגור", code="event_resolved")
        if event.state == STATE_IN_PROGRESS and event.assigned_user_id and event.assigned_user_id != actor.id:
            raise ConflictError(
                "האירוע כבר משויך למפעיל אחר",
                code="event_already_claimed",
                details={"assigned_user_id": event.assigned_user_id},
            )
        if event.state == STATE_IN_PROGRESS and event.assigned_user_id == actor.id:
            return event  # idempotent

        # Compare-and-set so concurrent claims cannot both win (SQLite-friendly).
        if event.assigned_user_id is None and event.state in {STATE_NEW, LEGACY_ACKNOWLEDGED, STATE_IN_PROGRESS}:
            prev = self._snapshot(event)
            now = _utcnow()
            prev_rev = int(event.revision or 1)
            result = await self.session.execute(
                update(Event)
                .where(
                    Event.id == event_id,
                    Event.assigned_user_id.is_(None),
                    Event.revision == prev_rev,
                )
                .values(
                    state=STATE_IN_PROGRESS,
                    assigned_user_id=actor.id,
                    first_acknowledged_at=event.first_acknowledged_at or now,
                    first_response_at=event.first_response_at or now,
                    revision=prev_rev + 1,
                )
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "האירוע כבר משויך למפעיל אחר",
                    code="event_already_claimed",
                )
            await self.session.refresh(event)
            self.session.add(
                _activity(
                    event_id=event.id,
                    actor=actor,
                    action="claim",
                    previous=prev,
                    new=self._snapshot(event),
                )
            )
            return event

        raise ConflictError("לא ניתן לתפוס את האירוע", code="event_claim_failed")

    async def assign(
        self,
        event_id: str,
        actor: CurrentUser,
        *,
        assignee_user_id: str,
        expected_revision: int | None = None,
        note: str | None = None,
    ) -> Event:
        if not can_assign(actor):
            raise AppError("אין הרשאה לשייך מפעיל", code="forbidden", status_code=403)
        assignee = await self.session.get(User, assignee_user_id)
        if assignee is None:
            raise NotFoundError("מפעיל היעד לא נמצא", code="assignee_not_found")

        event = await self.get_event(event_id, for_update=True)
        self._check_revision(event, expected_revision)
        if event.state == STATE_RESOLVED:
            raise ConflictError("לא ניתן לשייך אירוע סגור", code="event_resolved")

        prev = self._snapshot(event)
        now = _utcnow()
        was_reassign = event.assigned_user_id is not None and event.assigned_user_id != assignee_user_id
        event.assigned_user_id = assignee_user_id
        if event.state in {STATE_NEW, LEGACY_ACKNOWLEDGED}:
            event.state = STATE_IN_PROGRESS
        if event.first_acknowledged_at is None:
            event.first_acknowledged_at = now
        if event.first_response_at is None:
            event.first_response_at = now
        event.revision = int(event.revision or 1) + 1
        action = "reassign" if was_reassign else "assign"
        meta = {"note": note} if note else {}
        self.session.add(
            _activity(
                event_id=event.id,
                actor=actor,
                action=action,
                previous=prev,
                new=self._snapshot(event),
                metadata=meta,
            )
        )
        return event

    async def add_note(
        self,
        event_id: str,
        actor: CurrentUser,
        *,
        text: str,
        expected_revision: int | None = None,
    ) -> Event:
        text = (text or "").strip()
        if not text:
            raise ValidationAppError("נדרשת הערה", details={"errors": ["text required"]})
        if len(text) > 4000:
            raise ValidationAppError("הערה ארוכה מדי", details={"errors": ["max 4000"]})

        event = await self.get_event(event_id, for_update=True)
        self._check_revision(event, expected_revision)
        prev = self._snapshot(event)
        now = _utcnow()
        if event.first_response_at is None:
            event.first_response_at = now
        event.revision = int(event.revision or 1) + 1
        self.session.add(
            _activity(
                event_id=event.id,
                actor=actor,
                action="note",
                previous=prev,
                new=self._snapshot(event),
                metadata={"text": text},
            )
        )
        return event

    async def resolve(
        self,
        event_id: str,
        actor: CurrentUser,
        *,
        disposition: str,
        reason: str | None = None,
        expected_revision: int | None = None,
    ) -> Event:
        disp = (disposition or "").strip().lower()
        if disp not in DISPOSITIONS:
            raise ValidationAppError(
                "סיווג סגירה לא תקין",
                details={"allowed": sorted(DISPOSITIONS)},
            )
        event = await self.get_event(event_id, for_update=True)
        self._check_revision(event, expected_revision)
        if event.state == STATE_RESOLVED:
            raise ConflictError("האירוע כבר סגור", code="event_already_resolved")
        if event.state not in {STATE_IN_PROGRESS, STATE_NEW, LEGACY_ACKNOWLEDGED}:
            raise ConflictError("מעבר מצב לא חוקי", code="invalid_transition")

        # Prefer assigned operator; admins may resolve unassigned/new after implicit claim.
        if event.assigned_user_id and event.assigned_user_id != actor.id and not can_assign(actor):
            raise AppError("רק המפעיל המשויך או מנהל יכולים לסגור", code="forbidden", status_code=403)

        prev = self._snapshot(event)
        now = _utcnow()
        if event.assigned_user_id is None:
            event.assigned_user_id = actor.id
        if event.first_acknowledged_at is None:
            event.first_acknowledged_at = now
        if event.first_response_at is None:
            event.first_response_at = now
        event.state = STATE_RESOLVED
        event.resolution_disposition = disp
        event.resolution_reason = (reason or "").strip() or None
        event.resolved_at = now
        event.resolved_by_user_id = actor.id
        event.revision = int(event.revision or 1) + 1
        self.session.add(
            _activity(
                event_id=event.id,
                actor=actor,
                action="resolve",
                previous=prev,
                new=self._snapshot(event),
                metadata={"disposition_he": DISPOSITION_HE.get(disp)},
            )
        )
        return event

    async def reopen(
        self,
        event_id: str,
        actor: CurrentUser,
        *,
        reason: str,
        expected_revision: int | None = None,
    ) -> Event:
        if not can_reopen(actor):
            raise AppError("אין הרשאה לפתיחה מחדש", code="forbidden", status_code=403)
        reason = (reason or "").strip()
        if not reason:
            raise ValidationAppError("נדרשת סיבת פתיחה מחדש")

        event = await self.get_event(event_id, for_update=True)
        self._check_revision(event, expected_revision)
        if event.state != STATE_RESOLVED:
            raise ConflictError("ניתן לפתוח מחדש רק אירוע סגור", code="invalid_transition")

        prev = self._snapshot(event)
        event.state = STATE_IN_PROGRESS
        event.resolution_disposition = None
        event.resolution_reason = None
        event.resolved_at = None
        event.resolved_by_user_id = None
        event.revision = int(event.revision or 1) + 1
        self.session.add(
            _activity(
                event_id=event.id,
                actor=actor,
                action="reopen",
                previous=prev,
                new=self._snapshot(event),
                metadata={"reason": reason},
            )
        )
        return event

    async def legacy_acknowledge(self, event_id: str, actor: CurrentUser) -> Event:
        """Deprecated compatibility: claim semantics without disposition.

        Does **not** mark a confirmed security threat. Prefer ``claim``.
        """
        return await self.claim(event_id, actor)

    async def list_activity(self, event_id: str) -> list[EventActivity]:
        await self.get_event(event_id)
        result = await self.session.execute(
            select(EventActivity)
            .where(EventActivity.event_id == event_id)
            .order_by(EventActivity.created_at.asc(), EventActivity.id.asc())
        )
        return list(result.scalars().all())

    def _check_revision(self, event: Event, expected: int | None) -> None:
        if expected is None:
            return
        if int(event.revision or 1) != int(expected):
            raise ConflictError(
                "גרסת האירוע השתנתה",
                code="event_revision_conflict",
                details={"revision": event.revision},
            )

    @staticmethod
    def _snapshot(event: Event) -> dict[str, Any]:
        return {
            "state": event.state,
            "assigned_user_id": event.assigned_user_id,
            "resolution_disposition": event.resolution_disposition,
            "revision": int(event.revision or 1),
        }


async def record_system_created(session: AsyncSession, event: Event) -> None:
    """Append creation activity (same transaction as event insert when possible)."""
    session.add(
        _activity(
            event_id=event.id,
            actor=None,
            action="created",
            new={
                "state": event.state,
                "type": event.type,
                "severity": event.severity,
                "camera_id": event.camera_id,
                "rule_id": event.rule_id,
            },
        )
    )


async def bump_revision_and_activity_media(
    session: AsyncSession,
    event: Event,
    *,
    media_status: str,
) -> None:
    """After media write: bump revision + activity so clients can reconcile."""
    prev_rev = int(event.revision or 1)
    event.revision = prev_rev + 1
    event.media_status = media_status
    session.add(
        _activity(
            event_id=event.id,
            actor=None,
            action="media_updated",
            previous={"revision": prev_rev, "media_status": event.media_status},
            new={"revision": event.revision, "media_status": media_status},
        )
    )


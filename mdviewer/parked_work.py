"""Named, durable sets of documents, independent from hot-exit session ownership."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from mdviewer.notes_store import NoteStore
from mdviewer.session import SessionSnapshot, TabSnapshot


@dataclass(frozen=True)
class GroupSummary:
    id: str
    name: str
    next_step: str
    parked_utc: str
    member_count: int
    active_index: int


@dataclass(frozen=True)
class Group(GroupSummary):
    members: tuple[TabSnapshot, ...]


_SUMMARY = "id, name, next_step, parked_utc, member_count, active_index"


class Claim:
    """Exclusive restore lease. Process exit releases it without consuming any data."""

    def __init__(self, store: NoteStore, group: Group, lock: BinaryIO, path: Path) -> None:
        self.group = group
        self._store = store
        self._lock = lock
        self._path = path

    def __enter__(self) -> Group:
        return self.group

    def __exit__(self, *_exc) -> None:
        self.release()

    def release(self) -> None:
        """Leave the persisted group available for a later restoration."""
        self._lock.close()

    def finish(self) -> None:
        """Consume the group only after the caller's restored session is durable."""
        if self._lock.closed:
            raise RuntimeError("Cannot finish a released parked group")
        with self._store._database() as db:
            db.execute("DELETE FROM parked_groups WHERE id=?", (self.group.id,))
        # Unlink only after commit. Finishing is the last use of this UUID.
        try:
            self._path.unlink(missing_ok=True)
        finally:
            self.release()


class ParkedWork:
    def __init__(self, store: NoteStore) -> None:
        self.store = store

    def park(
        self, name: str, next_step: str, members: Sequence[TabSnapshot], active_index: int,
    ) -> Group:
        name = name.strip()
        next_step = next_step.strip()
        if not name or not members:
            raise ValueError("Enter a group name and select at least one document")
        if len(next_step.splitlines()) > 1:
            raise ValueError("Write the next step on one line")
        if not 0 <= active_index < len(members):
            raise ValueError("Active document is outside the group")
        saved = []
        for tab in members:
            if (tab.clipboard_mode or tab.clipboard_project) and not tab.file_path:
                raise ValueError("Save a copy of the clipboard document before parking it")
            saved.append(replace(tab, member_id=tab.member_id or str(uuid4()), resumed_members=None,
                                 text=None if tab.note_id else tab.text))
        if len({tab.member_id for tab in saved}) != len(saved):
            raise ValueError("Each parked document needs a distinct member ID")
        payload = SessionSnapshot(saved, active_index).to_json()
        # Validate and detach from caller-owned lists (in particular review comments).
        snapshot = SessionSnapshot.from_json(payload)
        group = Group(str(uuid4()), name, next_step, datetime.now(timezone.utc).isoformat(),
                      len(saved), active_index, tuple(snapshot.tabs))
        with self.store._database() as db:
            db.execute(f"INSERT INTO parked_groups({_SUMMARY}, snapshot) VALUES(?,?,?,?,?,?,?)",
                       (group.id, group.name, group.next_step, group.parked_utc,
                        group.member_count, group.active_index, payload))
        return group

    def list_groups(self) -> list[GroupSummary]:
        with self.store._database() as db:
            rows = db.execute(f"SELECT {_SUMMARY} FROM parked_groups ORDER BY parked_utc DESC, id")
            return [GroupSummary(*row) for row in rows]

    def claim(self, group_id: str) -> Claim:
        """Claim and reread a group; raise BlockingIOError when another window owns it."""
        try:
            if str(UUID(group_id)) != group_id:
                raise ValueError
        except ValueError:
            raise FileNotFoundError("Parked group is no longer available") from None
        # A group can be consumed between the picker listing it and activation.
        with self.store._database() as db:
            if not db.execute("SELECT 1 FROM parked_groups WHERE id=?", (group_id,)).fetchone():
                raise FileNotFoundError("Parked group is no longer available")
        folder = self.store.path.with_name(self.store.path.name + ".locks")
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / group_id
        lock = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+b")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.store._database() as db:
                row = db.execute(f"SELECT {_SUMMARY},snapshot FROM parked_groups WHERE id=?",
                                 (group_id,)).fetchone()
            if row is None:
                raise FileNotFoundError("Parked group is no longer available")
            snapshot = SessionSnapshot.from_json(row[-1])
            if len(snapshot.tabs) != row[4] or snapshot.active_tab != row[5]:
                raise ValueError("Invalid parked member list")
            group = Group(*row[:-1], tuple(snapshot.tabs))
            return Claim(self.store, group, lock, path)
        except BaseException:
            lock.close()
            raise

"""In-memory snapshots, shared with the activity observer without a Qt dependency."""
from dataclasses import dataclass

from app.mascot.surfaces import WindowBox


@dataclass(frozen=True)
class Snapshot:
    boxes: tuple[WindowBox, ...]
    foreground: dict | None
    source: str = ""


current: Snapshot | None = None

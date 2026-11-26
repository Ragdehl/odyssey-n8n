"""Safe raw-text storage primitives for Odyssey Core."""

from .repository import (
    ConcurrentNoteUpdateError,
    InvalidNotePath,
    NoteAlreadyExistsError,
    NoteUnavailableError,
    VaultAccessError,
    VaultRepository,
)

__all__ = [
    "ConcurrentNoteUpdateError",
    "InvalidNotePath",
    "NoteAlreadyExistsError",
    "NoteUnavailableError",
    "VaultAccessError",
    "VaultRepository",
]

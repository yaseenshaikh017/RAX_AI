"""
RAX Permission & Safety System
===============================
Three-tier permission model enforcing safety for all tool executions.

Level 1 (AUTO):   Harmless, read-only, or trivially reversible actions.
Level 2 (CONFIRM): State-mutating but low-risk. Lightweight spoken/UI confirm.
Level 3 (STRICT):  Destructive, security-sensitive, or irreversible. Hard block.
"""

from __future__ import annotations

from enum import IntEnum
from dataclasses import dataclass, field
from typing import Optional


class PermissionLevel(IntEnum):
    """Risk classification for tool actions."""
    AUTO = 1       # Execute immediately, no confirmation
    CONFIRM = 2    # Lightweight confirmation (voice or UI click)
    STRICT = 3     # Hard confirmation required (UI click + audit log)


@dataclass
class ActionPolicy:
    """
    Defines the security policy for a specific action.

    Attributes:
        level: The base permission level.
        reversible: Whether the action can be undone.
        requires_path_validation: Whether file/folder paths must be validated.
        blocked_patterns: Regex patterns that, if matched, block execution entirely.
        description: Human-readable explanation of what this policy covers.
    """
    level: PermissionLevel
    reversible: bool = True
    requires_path_validation: bool = False
    blocked_patterns: list[str] = field(default_factory=list)
    description: str = ""


# ── Default Policy Registry ──────────────────────────────────────────────────
# Maps action domain -> ActionPolicy
DEFAULT_POLICIES: dict[str, ActionPolicy] = {
    # Level 1 - Auto
    "open": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Open an app, file, folder, or URL (generic open action)",
    ),
    "open_app": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Open a macOS application",
    ),
    "open_folder": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Open a folder in Finder",
    ),
    "open_file": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Open a file with its default application",
    ),
    "open_url": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Open a URL in the default browser",
    ),
    "set_timer": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Set a countdown timer",
    ),
    "set_reminder": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Create a reminder",
    ),
    "read_history": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=False,
        description="Read command/action history",
    ),
    "focus_app": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Bring an app window to front",
    ),
    "switch_mode": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Switch RAX operational mode",
    ),
    "play_media": ActionPolicy(
        level=PermissionLevel.AUTO,
        reversible=True,
        description="Play or control media playback",
    ),

    # Level 2 - Confirm
    "close_app": ActionPolicy(
        level=PermissionLevel.CONFIRM,
        reversible=False,
        description="Close a running application",
    ),
    "create_folder": ActionPolicy(
        level=PermissionLevel.CONFIRM,
        reversible=True,
        requires_path_validation=True,
        description="Create a new folder",
    ),
    "move_file": ActionPolicy(
        level=PermissionLevel.CONFIRM,
        reversible=True,
        requires_path_validation=True,
        description="Move a file to a new location",
    ),
    "rename_file": ActionPolicy(
        level=PermissionLevel.CONFIRM,
        reversible=True,
        requires_path_validation=True,
        description="Rename a file or folder",
    ),
    "create_note": ActionPolicy(
        level=PermissionLevel.CONFIRM,
        reversible=True,
        description="Create a text note",
    ),
    "close_all_except": ActionPolicy(
        level=PermissionLevel.CONFIRM,
        reversible=False,
        description="Close all apps except specified ones",
    ),

    # Level 3 - Strict
    "delete_file": ActionPolicy(
        level=PermissionLevel.STRICT,
        reversible=False,
        requires_path_validation=True,
        description="Permanently delete a file",
    ),
    "shell_command": ActionPolicy(
        level=PermissionLevel.STRICT,
        reversible=False,
        blocked_patterns=[
            r"rm\s+-rf\s+/",
            r"sudo\s+rm",
            r"mkfs",
            r"dd\s+if=",
            r">\s*/dev/",
            r"chmod\s+777\s+/",
            r"curl.*\|\s*bash",
            r"wget.*\|\s*sh",
        ],
        description="Execute an arbitrary shell command",
    ),
    "kill_process": ActionPolicy(
        level=PermissionLevel.STRICT,
        reversible=False,
        description="Force-kill a running process",
    ),
    "shutdown": ActionPolicy(
        level=PermissionLevel.STRICT,
        reversible=False,
        description="Shutdown or restart the system",
    ),
}


def get_policy(action_name: str) -> ActionPolicy:
    """
    Look up the security policy for a named action.
    Falls back to STRICT if the action is unknown (safe by default).
    """
    return DEFAULT_POLICIES.get(
        action_name,
        ActionPolicy(
            level=PermissionLevel.STRICT,
            reversible=False,
            description=f"Unknown action: {action_name}",
        ),
    )

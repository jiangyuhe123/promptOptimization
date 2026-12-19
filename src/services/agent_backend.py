"""Construct the Agent filesystem backend scoped to the skills directory."""

from pathlib import Path

from deepagents.backends.filesystem import FilesystemBackend


def create_agent_backend(skills_dir: Path) -> FilesystemBackend:
    """Read-only-by-convention backend limited to prompt skill files.

    The prompt optimizer only needs to read SKILL.md references; scoping the
    backend to the skills directory keeps the rest of the project private.
    """
    return FilesystemBackend(root_dir=skills_dir, virtual_mode=True)
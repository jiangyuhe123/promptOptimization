"""Prompt skill registry backed by SKILL.md files under the skills directory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_SKILLS_DIR = _PROJECT_ROOT / "skills"


@dataclass(frozen=True)
class PromptSkill:
    id: str
    name: str
    description: str
    content: str
    path: Path
    display_names: dict[str, str] = field(default_factory=dict)
    descriptions: dict[str, str] = field(default_factory=dict)

    def public_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "display_name": self.display_names,
            "description_i18n": self.descriptions,
        }


class PromptSkillRegistry:
    """Discover prompt skills from ``<skills_dir>/<folder>/SKILL.md``."""

    def __init__(self, skills_dir: Path | None = None) -> None:
        self._skills_dir = skills_dir or _DEFAULT_SKILLS_DIR

    def list_skills(self) -> list[PromptSkill]:
        skills: list[PromptSkill] = []
        if not self._skills_dir.is_dir():
            return skills
        for skill_file in sorted(self._skills_dir.glob("*/SKILL.md")):
            skill = self._load(skill_file)
            if skill is not None:
                skills.append(skill)
        return skills

    def get(self, skill_id: str) -> PromptSkill | None:
        for skill in self.list_skills():
            if skill.id == skill_id:
                return skill
        return None

    def _load(self, skill_file: Path) -> PromptSkill | None:
        text = skill_file.read_text(encoding="utf-8")
        frontmatter, body = _split_frontmatter(text)
        name = str(frontmatter.get("name") or skill_file.parent.name).strip()
        description = str(frontmatter.get("description") or "").strip()
        if not name:
            return None
        return PromptSkill(
            id=skill_file.parent.name,
            name=name,
            description=description,
            content=body.strip(),
            path=skill_file,
            display_names=_localized_map(frontmatter.get("display_name")),
            descriptions=_localized_map(frontmatter.get("description_i18n")),
        )


def _localized_map(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): str(text).strip()
        for key, text in value.items()
        if isinstance(text, str) and text.strip()
    }


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            try:
                metadata = yaml.safe_load(parts[1])
            except yaml.YAMLError:
                metadata = None
            if isinstance(metadata, dict):
                return metadata, parts[2]
    return {}, text
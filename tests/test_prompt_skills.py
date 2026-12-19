"""Tests for the prompt skill registry."""

from pathlib import Path

from services.prompt_skills import PromptSkillRegistry


def _write_skill(root: Path, folder: str, name: str, description: str, body: str) -> None:
    skill_dir = root / folder
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n",
        encoding="utf-8",
    )


def test_registry_loads_frontmatter_and_body(tmp_path):
    _write_skill(tmp_path, "demo-skill", "demo", "示例技能", "# 规范\n第一步")
    registry = PromptSkillRegistry(tmp_path)

    skills = registry.list_skills()
    assert len(skills) == 1
    skill = skills[0]
    assert skill.id == "demo-skill"
    assert skill.name == "demo"
    assert skill.description == "示例技能"
    assert skill.content.startswith("# 规范")
    assert "---" not in skill.content


def test_registry_get_and_unknown_id(tmp_path):
    _write_skill(tmp_path, "demo-skill", "demo", "示例技能", "body")
    registry = PromptSkillRegistry(tmp_path)

    assert registry.get("demo-skill") is not None
    assert registry.get("missing") is None


def test_registry_missing_directory_returns_empty(tmp_path):
    registry = PromptSkillRegistry(tmp_path / "does-not-exist")
    assert registry.list_skills() == []


def test_registry_falls_back_to_folder_name_without_frontmatter(tmp_path):
    skill_dir = tmp_path / "plain-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("# 无 frontmatter 的技能", encoding="utf-8")

    skill = PromptSkillRegistry(tmp_path).get("plain-skill")
    assert skill is not None
    assert skill.name == "plain-skill"


def test_project_ships_z_image_turbo_skill():
    skill = PromptSkillRegistry().get("z-image-turbo-prompt")
    assert skill is not None
    assert "画面内容" in skill.content
    assert skill.public_payload() == {
        "id": skill.id,
        "name": skill.name,
        "description": skill.description,
    }


def test_project_ships_minimax_h3_skill():
    skill = PromptSkillRegistry().get("minimax-h3-prompt-standardizer")
    assert skill is not None
    assert skill.name == "minimax-h3-prompt-standardizer"
    assert "MiniMax H3" in skill.content
    assert {s.id for s in PromptSkillRegistry().list_skills()} == {
        "z-image-turbo-prompt",
        "minimax-h3-prompt-standardizer",
    }
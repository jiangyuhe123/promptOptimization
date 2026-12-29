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
    payload = skill.public_payload()
    assert payload["id"] == skill.id
    assert payload["name"] == skill.name
    assert payload["description"] == skill.description


def test_localized_skill_metadata(tmp_path):
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: demo-skill\n"
        "description: 默认描述\n"
        "display_name:\n"
        "  zh-CN: 演示技能\n"
        "  en: Demo Skill\n"
        "description_i18n:\n"
        "  en: English description\n"
        "---\n\nbody\n",
        encoding="utf-8",
    )
    skill = PromptSkillRegistry(tmp_path).get("demo-skill")
    assert skill.display_names == {"zh-CN": "演示技能", "en": "Demo Skill"}
    assert skill.descriptions == {"en": "English description"}
    payload = skill.public_payload()
    assert payload["display_name"]["en"] == "Demo Skill"
    assert payload["description_i18n"]["en"] == "English description"


def test_builtin_skills_have_bilingual_menu_metadata():
    registry = PromptSkillRegistry()
    zimage = registry.get("z-image-turbo-prompt")
    h3 = registry.get("minimax-h3-prompt-standardizer")
    assert zimage.display_names.get("en") and zimage.descriptions.get("en")
    assert h3.display_names.get("zh-CN") and h3.descriptions.get("zh-CN")


def test_project_ships_minimax_h3_skill():
    skill = PromptSkillRegistry().get("minimax-h3-prompt-standardizer")
    assert skill is not None
    assert skill.name == "minimax-h3-prompt-standardizer"
    assert "MiniMax H3" in skill.content
    assert {s.id for s in PromptSkillRegistry().list_skills()} == {
        "z-image-turbo-prompt",
        "minimax-h3-prompt-standardizer",
    } | EXTRACTED_H3_SKILLS


EXTRACTED_H3_SKILLS = {
    "3d-animation-short-generator",
    "brand-promo-video-generator",
    "co-op-game-intro-generator",
    "h3-prompt-writing",
    "handdrawn-live-video-generator",
    "minimalist-product-ad-generator",
    "music-video-subtitle-generator",
    "paper-collage-explainer-generator",
    "papercraft-stop-motion-explainer",
}


def test_project_ships_extracted_h3_skills():
    registry = PromptSkillRegistry()
    for skill_id in EXTRACTED_H3_SKILLS:
        skill = registry.get(skill_id)
        assert skill is not None, skill_id
        assert skill.display_names.get("zh-CN") and skill.display_names.get("en")
        assert skill.descriptions.get("zh-CN")

    official = registry.get("h3-prompt-writing")
    assert "/h3-prompt-writing/references/base-en.txt" in official.content
    assert official.path.parent.joinpath("references/base-en.txt").is_file()
    assert official.path.parent.joinpath("references/ref-en.txt").is_file()

    # Style skills originally required MiniMax Hub media tools; the extracted
    # versions must carry the chat-only adaptation and absolute reference paths.
    for skill_id in EXTRACTED_H3_SKILLS - {"h3-prompt-writing"}:
        skill = registry.get(skill_id)
        assert "Local Adaptation" in skill.content, skill_id
        assert "【最终提示词】" in skill.content, skill_id
    animation = registry.get("3d-animation-short-generator")
    assert "/3d-animation-short-generator/references/shot-table-spec.md" in animation.content
    assert animation.path.parent.joinpath("references/shot-table-spec.md").is_file()
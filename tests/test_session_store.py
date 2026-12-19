"""Tests for the file-backed conversation store."""

from services.session_store import SessionStore


def test_create_list_and_reload_from_disk(tmp_path):
    store = SessionStore(tmp_path)
    created = store.create("s1", "skill-a", "新的对话")
    assert created["skill_id"] == "skill-a"
    assert "messages" not in created

    reloaded = SessionStore(tmp_path)
    assert reloaded.get("s1")["id"] == "s1"
    assert reloaded.list_sessions()[0]["title"] == "新的对话"


def test_append_messages_sets_title_once_and_keeps_final_prompt(tmp_path):
    store = SessionStore(tmp_path)
    store.create("s1", "skill-a")
    store.append_messages("s1", [
        {"role": "user", "content": "  一只猫在窗台上晒太阳  "},
        {"role": "assistant", "content": "回答", "final_prompt": "正文"},
    ])
    store.append_messages("s1", [{"role": "user", "content": "第二个问题"}])

    session = store.get("s1")
    assert session["title"] == "一只猫在窗台上晒太阳"
    messages = store.get_messages("s1")
    assert len(messages) == 3
    assert messages[1]["final_prompt"] == "正文"


def test_delete_and_missing_session(tmp_path):
    store = SessionStore(tmp_path)
    store.create("s1", "skill-a")
    store.delete("s1")
    assert store.get("s1") is None
    assert store.get_messages("s1") == []
    assert store.append_messages("s1", [{"role": "user", "content": "x"}]) is None
    store.delete("s1")  # idempotent


def test_corrupt_file_is_ignored(tmp_path):
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    store = SessionStore(tmp_path)
    assert store.list_sessions() == []
    assert store.get("bad") is None


def test_create_reuses_untouched_empty_session(tmp_path):
    store = SessionStore(tmp_path)
    first = store.create("s1", "skill-a")
    again = store.create("s2", "skill-a")
    assert again["id"] == first["id"]
    assert len(store.list_sessions()) == 1

    # Once used, a fresh create makes a new session; other skills unaffected.
    store.append_messages("s1", [{"role": "user", "content": "hi"}])
    assert store.create("s3", "skill-a")["id"] == "s3"
    assert store.create("s4", "skill-b")["id"] == "s4"


def test_prune_empty_keeps_newest_per_skill_and_used_sessions(tmp_path):
    store = SessionStore(tmp_path)
    store.create("used", "skill-a")
    store.append_messages("used", [{"role": "user", "content": "hi"}])
    # Bypass create-dedup to simulate files left by an older buggy client.
    for name in ("old-empty", "new-empty", "other-skill"):
        store._write(name, {
            "id": name,
            "skill_id": "skill-a" if name != "other-skill" else "skill-b",
            "title": "新的对话",
            "created_at": f"2026-01-0{len(name) % 9 + 1}T00:00:00+00:00",
            "updated_at": f"2026-01-0{len(name) % 9 + 1}T00:00:00+00:00",
            "messages": [],
        })
    removed = store.prune_empty()
    remaining = {s["id"] for s in store.list_sessions()}
    assert removed == 1
    assert "used" in remaining and "other-skill" in remaining
    assert len(remaining & {"old-empty", "new-empty"}) == 1


def test_sessions_sorted_by_recency(tmp_path):
    store = SessionStore(tmp_path)
    store.create("old", "skill-a")
    store.create("new", "skill-b")
    store.append_messages("old", [{"role": "user", "content": "最新活动"}])
    assert [s["id"] for s in store.list_sessions()] == ["old", "new"]
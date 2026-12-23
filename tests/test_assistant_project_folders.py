"""项目本地文件夹（CR-416）：命名、幂等创建、README 与运行记录。"""

import json
import re
from pathlib import Path
from types import SimpleNamespace

from idca.domains.assistant.project_folders import (
    append_conversation_run,
    append_project_run,
    build_project_folder_context,
    ensure_local_project_folder,
    ensure_project_folder,
    find_conversation_folder,
    is_allowed_artifact_path,
    is_deliverable_request,
    is_legacy_answer_artifact,
    rename_project_folder,
)


def test_project_folder_named_by_creation_time_and_holds_logs(tmp_path: Path):
    settings = SimpleNamespace(projects_root=tmp_path, edition="single")
    meta = ensure_project_folder(settings, "tenant-a", "user-a", "打断阿文")
    folder = Path(meta["path"])
    assert re.match(r"^\d{8}-\d{6}-打断阿文$", folder.name)
    assert meta["created"] is True
    assert (folder / "README.md").is_file()
    assert (folder / ".idca-project.json").is_file()
    # 项目文件夹内直接放 README / 日志 / 会话文件，不再创建更小的子目录
    assert not any(item.is_dir() for item in folder.iterdir())

    again = ensure_project_folder(settings, "tenant-a", "user-a", "打断阿文")
    assert again["path"] == folder
    assert again["created"] is False

    # 普通回答不生成「回答文档」产出
    artifact = append_project_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        project="打断阿文",
        run_id="run-1",
        session_id="sess-1",
        status="completed",
        engine="llm",
        model="deepseek-flash",
        user_text="你好",
        assistant_text="你好，这里是答复。",
    )
    assert artifact is None
    assert not (folder / "answer-run-1.md").exists()
    log_lines = (folder / "assistant.log").read_text(encoding="utf-8").splitlines()
    assert len(log_lines) == 1
    assert json.loads(log_lines[0])["run_id"] == "run-1"
    transcript = (folder / "conversation-sess-1.md").read_text(encoding="utf-8")
    assert "你好，这里是答复。" in transcript
    assert "deepseek-flash" in transcript

    # 明确要求交付物时才写入命名产出，且路径仍受账号隔离约束
    delivered = append_project_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        project="打断阿文",
        run_id="run-2",
        session_id="sess-1",
        status="completed",
        engine="llm",
        model="deepseek-flash",
        user_text="帮我生成一份法律分析报告",
        assistant_text="法律分析结论。",
        deliverable_title="法律分析报告",
    )
    assert delivered is not None
    assert delivered["name"] == "法律分析报告.md"
    assert delivered["title"] == "法律分析报告.md"
    assert Path(delivered["path"]).is_file()
    assert delivered["content"] == "法律分析结论。"
    assert "法律分析结论。" in (folder / "法律分析报告.md").read_text(
        encoding="utf-8"
    )
    assert is_allowed_artifact_path(
        settings, "tenant-a", "user-a", delivered["path"]
    ) is not None
    assert is_allowed_artifact_path(
        settings, "tenant-b", "user-a", delivered["path"]
    ) is None
    outside = tmp_path.parent / "outside-artifact.txt"
    outside.write_text("not allowed", encoding="utf-8")
    assert is_allowed_artifact_path(
        settings, "tenant-a", "user-a", str(outside)
    ) is None


def test_project_folder_context_reads_text_and_lists_binaries(tmp_path: Path):
    settings = SimpleNamespace(projects_root=tmp_path, edition="single")
    meta = ensure_project_folder(settings, "tenant-a", "user-a", "资料项目")
    folder = Path(meta["path"])
    (folder / "说明.md").write_text("# 说明\n\n这是用户资料。", encoding="utf-8")
    (folder / "sub").mkdir()
    (folder / "sub" / "app.py").write_text("print('hi')", encoding="utf-8")
    (folder / ".env").write_text("SECRET=do-not-send", encoding="utf-8")
    (folder / "answer-run_old.md").write_text("旧回答文档", encoding="utf-8")
    (folder / "report.docx").write_bytes(b"PK\x03\x04binary")
    context = build_project_folder_context(
        settings, "tenant-a", "user-a", "资料项目"
    )
    assert "【当前项目文件夹】" in context
    assert "说明.md" in context
    assert "这是用户资料。" in context
    assert "sub/app.py" in context
    assert "print('hi')" in context
    assert "report.docx" in context
    assert "SECRET=do-not-send" not in context
    assert "answer-run_old.md" not in context
    assert "本目录由" not in context


def test_project_context_reads_selected_local_folder(tmp_path: Path):
    settings = SimpleNamespace(
        projects_root=tmp_path / "projects",
        recent_root=tmp_path / "recent",
        edition="single",
    )
    local = tmp_path / "用户资料"
    local.mkdir()
    (local / "资料.md").write_text("本地文件夹中的关键事实：紫色海豚。", encoding="utf-8")
    ensure_local_project_folder(
        settings, "tenant-a", "user-a", "本地资料", str(local)
    )
    context = build_project_folder_context(settings, "tenant-a", "user-a", "本地资料")
    assert "资料.md" in context
    assert "紫色海豚" in context
    assert "本目录由" not in context


def test_project_folders_are_scoped_by_owner(tmp_path: Path):
    settings = SimpleNamespace(projects_root=tmp_path, edition="single")
    first = ensure_project_folder(settings, "tenant-a", "user-a", "同名项目")
    second = ensure_project_folder(settings, "tenant-a", "user-b", "同名项目")
    assert first["path"] != second["path"]


def test_local_project_folder_is_used_in_place(tmp_path: Path):
    settings = SimpleNamespace(
        projects_root=tmp_path / "projects",
        recent_root=tmp_path / "recent",
        edition="single",
    )
    local_folder = tmp_path / "用户已有文件夹"
    local_folder.mkdir()
    meta = ensure_local_project_folder(
        settings, "tenant-a", "user-a", "本地项目", str(local_folder)
    )
    assert Path(meta["path"]).resolve() == local_folder.resolve()
    assert meta["created"] is True
    assert (local_folder / "README.md").is_file()
    same = ensure_local_project_folder(
        settings, "tenant-a", "user-a", "本地项目", str(local_folder)
    )
    assert same["created"] is False
    renamed = rename_project_folder(
        settings, "tenant-a", "user-a", "本地项目", "本地项目新名"
    )
    assert Path(renamed["path"]).resolve() == local_folder.resolve()
    assert local_folder.name == "用户已有文件夹"
    append_project_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        project="本地项目新名",
        run_id="run-local",
        session_id="sess-local",
        status="completed",
        user_text="测试本地项目",
        assistant_text="写入本地文件夹",
    )
    assert (local_folder / "assistant.log").is_file()
    assert (local_folder / "MEMORY.md").is_file()
    assert "写入本地文件夹" in (
        local_folder / "conversation-sess-local.md"
    ).read_text(encoding="utf-8")


def test_recent_conversation_folder_and_logs(tmp_path: Path):
    settings = SimpleNamespace(
        projects_root=tmp_path / "projects",
        recent_root=tmp_path / "recent",
        edition="single",
    )
    artifact = append_conversation_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        session_id="sess-recent",
        title="隐私政策咨询",
        run_id="run-1",
        status="completed",
        engine="llm",
        model="deepseek-flash",
        user_text="隐私政策怎么写",
        assistant_text="建议包含处理目的。",
    )
    # 普通问答不产生回答文档
    assert artifact is None
    folder = find_conversation_folder(
        settings, "tenant-a", "user-a", "sess-recent"
    )
    assert folder is not None
    assert re.match(r"^\d{8}-\d{6}-隐私政策咨询$", folder.name)
    assert not any(item.is_dir() for item in folder.iterdir())
    assert not list(folder.glob("answer-run_*.md"))
    assert (folder / "assistant.log").is_file()
    transcript = (folder / "conversation.md").read_text(encoding="utf-8")
    assert "隐私政策怎么写" in transcript
    assert "建议包含处理目的。" in transcript
    second = append_conversation_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        session_id="sess-recent",
        title="隐私政策咨询",
        run_id="run-2",
        status="completed",
        user_text="第二问",
        assistant_text="第二答",
    )
    assert second is None
    assert find_conversation_folder(
        settings, "tenant-a", "user-a", "sess-recent"
    ) == folder
    assert "第二答" in (folder / "conversation.md").read_text(encoding="utf-8")

    # 明确要求交付物时，才生成一份命名文档作为产出
    delivered = append_conversation_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        session_id="sess-recent",
        title="隐私政策咨询",
        run_id="run-3",
        status="completed",
        user_text="帮我生成一份隐私政策调研报告",
        assistant_text="调研报告正文。",
        deliverable_title="隐私政策调研报告",
    )
    assert delivered is not None
    assert delivered["name"] == "隐私政策调研报告.md"
    assert Path(delivered["path"]).is_file()
    assert "调研报告正文。" in (folder / "隐私政策调研报告.md").read_text(
        encoding="utf-8"
    )
    assert delivered["content"] == "调研报告正文。"


def test_deliverable_detection_and_legacy_answer_filter():
    # 明确要报告/方案/文档等交付物
    assert is_deliverable_request("请产出一份法律分析报告")
    assert is_deliverable_request("帮我做一份调研报告")
    assert is_deliverable_request("把上面的内容整理成一份清单")
    assert is_deliverable_request("帮我写一份隐私政策")
    # 普通问答、咨询、修改建议（未实际生成文件）不算产出
    assert not is_deliverable_request("你好")
    assert not is_deliverable_request("请用三条要点介绍你能做什么")
    assert not is_deliverable_request("隐私政策怎么写")
    assert not is_deliverable_request("帮我分析一下这份隐私政策")
    assert not is_deliverable_request("帮我修改一行代码，保留原件")
    # 历史自动「回答文档」不再展示；真实命名的交付物保留
    assert is_legacy_answer_artifact(
        {"name": "answer-run_abc.md", "title": "回答文档.md"}
    )
    assert is_legacy_answer_artifact({"title": "回答文档.md"})
    assert not is_legacy_answer_artifact(
        {"name": "法律分析报告.md", "title": "法律分析报告.md"}
    )


def test_deferred_clarification_and_raw_tool_summary_are_not_deliverables(
    tmp_path: Path,
):
    settings = SimpleNamespace(
        projects_root=tmp_path / "projects",
        recent_root=tmp_path / "recent",
        edition="single",
    )
    clarification = append_conversation_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        session_id="sess-deferred",
        title="法律分析报告",
        run_id="run-1",
        status="completed",
        user_text="帮我生成一份法律分析报告",
        assistant_text="我这边可以写，但还需要你指定主题。请选一个方向，我立刻检索条文并出稿。",
        deliverable_title="帮我生成一份法律分析报告",
    )
    assert clarification is None
    tool_summary = append_conversation_run(
        settings,
        tenant_id="tenant-a",
        user_id="user-a",
        session_id="sess-deferred",
        title="法律分析报告",
        run_id="run-2",
        status="completed",
        user_text="帮我生成一份法律分析报告",
        assistant_text="可检索三部法律 210 条条文，或发起多轮法规问答。\n共命中 72 条候选条文（按相关度展示前 3 条）：",
        deliverable_title="帮我生成一份法律分析报告",
    )
    assert tool_summary is None
    folder = find_conversation_folder(
        settings, "tenant-a", "user-a", "sess-deferred"
    )
    assert folder is not None
    assert all(
        path.name in {"README.md", "MEMORY.md", "conversation.md"}
        for path in folder.glob("*.md")
    )


def test_rename_project_folder_preserves_creation_prefix(tmp_path: Path):

    settings = SimpleNamespace(projects_root=tmp_path, edition="single")
    meta = ensure_project_folder(settings, "tenant-a", "user-a", "旧项目名")
    old_folder = Path(meta["path"])
    prefix = old_folder.name[:15]
    renamed = rename_project_folder(
        settings, "tenant-a", "user-a", "旧项目名", "新项目名"
    )
    new_folder = Path(renamed["path"])
    assert new_folder.name.startswith(prefix)
    assert new_folder.name.endswith("-新项目名")
    assert new_folder.is_dir()
    assert not old_folder.exists()
    assert "新项目名" in (new_folder / "README.md").read_text(encoding="utf-8")

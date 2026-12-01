from pathlib import Path

from mas.git_ops import GitManager


def test_git_manager_branch_diff_and_commit(tmp_path: Path) -> None:
    git = GitManager(tmp_path)
    assert git.is_available()

    branch = git.create_feature_branch("Crea API de usuarios")
    assert branch.startswith("mas/crea-api-de-usuarios-")
    assert (tmp_path / ".git").exists()

    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    diff = git.diff_summary()
    assert "app.py" in diff

    commit_sha = git.commit_all("feat(mas): initial app")
    assert len(commit_sha) >= 7
    assert git.current_branch() == branch
    assert git.diff_summary() == ""

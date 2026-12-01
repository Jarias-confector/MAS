from pathlib import Path

import pytest

from mas.tools.workspace import WorkspaceTools
from mas.types import ToolCall


def test_workspace_file_operations_and_sandbox(tmp_path: Path) -> None:
    ws = WorkspaceTools(tmp_path)
    reg = ws.build_registry()

    assert ws.list_files() == "(workspace vacío)"

    res = reg.execute(ToolCall(id="1", name="write_file", arguments={"path": "app/main.py", "content": "print('hi')\n"}))
    assert not res.is_error
    assert "app/main.py" in ws.list_files()

    read_res = reg.execute(ToolCall(id="2", name="read_file", arguments={"path": "app/main.py"}))
    assert "1: print('hi')" in read_res.content

    edit_res = reg.execute(
        ToolCall(
            id="3",
            name="edit_file",
            arguments={"path": "app/main.py", "target_text": "hi", "replacement": "hello"},
        )
    )
    assert not edit_res.is_error
    assert (tmp_path / "app/main.py").read_text(encoding="utf-8") == "print('hello')\n"

    # Path traversal blocked
    escape_res = reg.execute(ToolCall(id="4", name="read_file", arguments={"path": "../secret.txt"}))
    assert escape_res.is_error
    assert "fuera del workspace" in escape_res.content


def test_workspace_run_command(tmp_path: Path) -> None:
    ws = WorkspaceTools(tmp_path)
    out = ws.run_command("python -c \"print(2 + 2)\"")
    assert "exit_code: 0" in out
    assert "4" in out


def test_unknown_tool_returns_error(tmp_path: Path) -> None:
    reg = WorkspaceTools(tmp_path).build_registry()
    res = reg.execute(ToolCall(id="x", name="nope", arguments={}))
    assert res.is_error

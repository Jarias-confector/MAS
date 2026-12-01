from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from mas.tools.registry import Tool, ToolRegistry

IGNORED_DIRS = {".git", ".mas", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
DEFAULT_MAX_OUTPUT_CHARS = 4_000


class WorkspaceTools:
    def __init__(self, root: Path, command_timeout: int = 60, max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.command_timeout = command_timeout
        self.max_output_chars = max_output_chars
        self._io_lock = threading.Lock()

    def _safe_path(self, rel_path: str) -> Path:
        candidate = (self.root / rel_path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError(f"Ruta fuera del workspace permitida: '{rel_path}'")
        return candidate

    def list_files(self, path: str = ".") -> str:
        base = self._safe_path(path)
        if not base.exists():
            return f"No existe: {path}"
        if base.is_file():
            return str(base.relative_to(self.root)).replace("\\", "/")

        entries: list[str] = []
        for item in sorted(base.rglob("*")):
            rel_parts = item.relative_to(self.root).parts
            if any(part in IGNORED_DIRS for part in rel_parts):
                continue
            if item.is_file():
                entries.append(str(item.relative_to(self.root)).replace("\\", "/"))
            if len(entries) >= 300:
                entries.append("... (truncado a 300 archivos)")
                break
        return "\n".join(entries) if entries else "(workspace vacío)"

    def read_file(self, path: str, start_line: int = 1, end_line: int = 120) -> str:
        target = self._safe_path(path)
        with self._io_lock:
            if not target.is_file():
                raise FileNotFoundError(f"Archivo no encontrado: {path}")
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(start_line))
        end = min(len(lines), max(start, int(end_line)))
        numbered = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
        header = f"Archivo: {path} (líneas {start}-{end} de {len(lines)})"
        body = "\n".join(numbered)
        return f"{header}\n{body}"[: self.max_output_chars]

    def write_file(self, path: str, content: str) -> str:
        target = self._safe_path(path)
        with self._io_lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return f"OK: escrito {path} ({len(content)} bytes)"

    def edit_file(self, path: str, target_text: str, replacement: str) -> str:
        target = self._safe_path(path)
        with self._io_lock:
            if not target.is_file():
                raise FileNotFoundError(f"Archivo no encontrado: {path}")
            original = target.read_text(encoding="utf-8")
            count = original.count(target_text)
            if count == 0:
                raise ValueError(f"Bloque objetivo no encontrado en '{path}'.")
            updated = original.replace(target_text, replacement)
            target.write_text(updated, encoding="utf-8")
        return f"OK: actualizado {path} ({count} reemplazo(s))"

    def run_command(self, command: str) -> str:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(self.root),
            capture_output=True,
            text=True,
            timeout=self.command_timeout,
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        parts = [f"exit_code: {proc.returncode}"]
        if out:
            parts.append(f"stdout:\n{out}")
        if err:
            parts.append(f"stderr:\n{err}")
        result = "\n".join(parts)
        return result[: self.max_output_chars]

    def build_registry(self) -> ToolRegistry:
        return ToolRegistry(
            [
                Tool(
                    name="list_files",
                    description="Lista los archivos dentro del workspace (o subdirectorio).",
                    parameters={
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "Ruta relativa al workspace (por defecto '.').",
                            }
                        },
                    },
                    handler=self.list_files,
                ),
                Tool(
                    name="read_file",
                    description="Lee un archivo del workspace con números de línea.",
                    parameters={
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Ruta relativa del archivo."},
                            "start_line": {"type": "integer", "description": "Línea inicial (1-based)."},
                            "end_line": {"type": "integer", "description": "Línea final inclusiva."},
                        },
                        "required": ["path"],
                    },
                    handler=self.read_file,
                ),
                Tool(
                    name="write_file",
                    description="Crea o sobrescribe un archivo en el workspace.",
                    parameters={
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Ruta relativa del archivo."},
                            "content": {"type": "string", "description": "Contenido completo del archivo."},
                        },
                        "required": ["path", "content"],
                    },
                    handler=self.write_file,
                ),
                Tool(
                    name="edit_file",
                    description="Reemplaza un bloque exacto de texto dentro de un archivo existente.",
                    parameters={
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Ruta relativa del archivo."},
                            "target_text": {"type": "string", "description": "Texto exacto a reemplazar."},
                            "replacement": {"type": "string", "description": "Texto nuevo."},
                        },
                        "required": ["path", "target_text", "replacement"],
                    },
                    handler=self.edit_file,
                ),
                Tool(
                    name="run_command",
                    description="Ejecuta un comando de terminal dentro del workspace (tests, linters, builds).",
                    parameters={
                        "type": "object",
                        "properties": {
                            "command": {"type": "string", "description": "Comando a ejecutar."},
                        },
                        "required": ["command"],
                    },
                    handler=self.run_command,
                ),
            ]
        )

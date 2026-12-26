"""Auditoría arquitectónica, de higiene y de seguridad del repositorio.

Usa exclusivamente la librería estándar (``ast``, ``unittest``, ``pathlib``).
"""

from __future__ import annotations

import ast
import os
import re
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(
    os.environ.get("AUDIT_PROJECT_ROOT", Path(__file__).resolve().parent.parent)
).resolve()
SRC_DIR = PROJECT_ROOT / "src"
SELF_PATH = Path(__file__).resolve()

LAYER_NAMES = {"domain", "application", "infrastructure", "presentation"}

FORBIDDEN_EXTERNAL_APPLICATION = {
    "django",
    "fastapi",
    "flask",
    "httpx",
    "psycopg",
    "psycopg2",
    "pymongo",
    "requests",
    "sqlalchemy",
    "sqlite3",
    "starlette",
}

FORBIDDEN_EXTERNAL_INFRASTRUCTURE = {
    "django",
    "fastapi",
    "flask",
    "starlette",
}

FORBIDDEN_EXTERNAL_PRESENTATION = {
    "httpx",
    "psycopg",
    "psycopg2",
    "pymongo",
    "requests",
    "sqlite3",
}

AI_REFERENCE_PATTERNS = (
    ".agents",
    "AGENTS.md",
    ".gemini",
    "-".join(("project", "engineering", "harness")),
    "project-layered-harness",
    "git-layered-workflow",
    "blueprint-library",
    "harness-scope-advisor",
    "harness-workflow-audit",
)

SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
)

PRODUCT_TEXT_EXTENSIONS = {
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".ps1",
    ".sh",
    ".py",
    ".toml",
    ".json",
}

PRODUCT_ROOT_FILES = (
    "main.py",
    "README.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "project.meta.yaml",
    ".gitignore",
    ".env.example",
    "pyproject.toml",
    "requirements.txt",
)


def _iter_product_text_files() -> list[Path]:
    files: list[Path] = []
    files.extend(_iter_python_files(SRC_DIR))
    files.extend(_iter_python_files(PROJECT_ROOT / "tests"))
    for root_name in PRODUCT_ROOT_FILES:
        path = PROJECT_ROOT / root_name
        if path.is_file():
            files.append(path)
    for subdir in (
        PROJECT_ROOT / "docs",
        PROJECT_ROOT / "scripts",
        PROJECT_ROOT / ".github" / "workflows",
    ):
        if not subdir.is_dir():
            continue
        for path in sorted(subdir.rglob("*")):
            if (
                path.is_file()
                and "__pycache__" not in path.parts
                and path.suffix.lower() in PRODUCT_TEXT_EXTENSIONS
            ):
                files.append(path)
    return files


def _is_noop_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return stmt.value.value is Ellipsis or isinstance(stmt.value.value, str)
    return False


def _iter_python_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(
        path
        for path in directory.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def _layer_for_file(file_path: Path) -> str | None:
    try:
        rel_parts = file_path.resolve().relative_to(SRC_DIR).parts
    except ValueError:
        return None
    if len(rel_parts) >= 2 and rel_parts[0] in LAYER_NAMES:
        return rel_parts[0]
    return None


def _resolve_import_targets(
    node: ast.Import | ast.ImportFrom,
    file_path: Path,
) -> list[tuple[str, str]]:
    """Retorna pares (top_level_pkg, sub_layer_o_vacio) para cada import."""
    targets: list[tuple[str, str]] = []

    if isinstance(node, ast.Import):
        for alias in node.names:
            parts = alias.name.split(".")
            top = parts[0]
            sub = parts[1] if top == "src" and len(parts) > 1 else ""
            targets.append((top, sub))
        return targets

    if node.level == 0:
        module = node.module or ""
        parts = module.split(".") if module else []
        if not parts:
            return targets
        top = parts[0]
        if top == "src":
            if len(parts) > 1:
                targets.append(("src", parts[1]))
            else:
                for alias in node.names:
                    targets.append(("src", alias.name.split(".")[0]))
        else:
            targets.append((top, ""))
        return targets

    try:
        rel = file_path.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        return targets
    pkg_parts = list(rel.parent.parts)
    up = node.level - 1
    if up > len(pkg_parts):
        return targets
    base_parts = pkg_parts[: len(pkg_parts) - up]
    module_parts = node.module.split(".") if node.module else []
    full_parts = base_parts + module_parts
    if not full_parts:
        return targets
    top = full_parts[0]
    if top == "src":
        if len(full_parts) > 1:
            targets.append(("src", full_parts[1]))
        else:
            for alias in node.names:
                targets.append(("src", alias.name.split(".")[0]))
    else:
        targets.append((top, ""))
    return targets


def _is_type_checking_guard(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def _collect_imports(
    node: ast.AST,
    *,
    in_type_checking: bool = False,
) -> list[tuple[int, str]]:
    """Recolecta (linea, nombre_enlazado) excluyendo __future__ y TYPE_CHECKING."""
    imported: list[tuple[int, str]] = []
    if isinstance(node, ast.If) and _is_type_checking_guard(node.test):
        for child in node.body:
            imported.extend(_collect_imports(child, in_type_checking=True))
        for child in node.orelse:
            imported.extend(_collect_imports(child, in_type_checking=in_type_checking))
        return imported

    if isinstance(node, ast.Import) and not in_type_checking:
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            imported.append((node.lineno, bound))
    elif isinstance(node, ast.ImportFrom) and not in_type_checking:
        if node.module == "__future__":
            return imported
        for alias in node.names:
            if alias.name == "*":
                continue
            if alias.asname == alias.name:
                continue
            bound = alias.asname or alias.name
            imported.append((node.lineno, bound))

    for child in ast.iter_child_nodes(node):
        if isinstance(node, ast.If) and _is_type_checking_guard(node.test):
            continue
        imported.extend(_collect_imports(child, in_type_checking=in_type_checking))
    return imported


def _collect_used_names(tree: ast.AST) -> set[str]:
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotations: list[ast.expr] = []
            if node.returns is not None:
                annotations.append(node.returns)
            for arg in (
                list(node.args.posonlyargs)
                + list(node.args.args)
                + list(node.args.kwonlyargs)
            ):
                if arg.annotation is not None:
                    annotations.append(arg.annotation)
            if node.args.vararg and node.args.vararg.annotation:
                annotations.append(node.args.vararg.annotation)
            if node.args.kwarg and node.args.kwarg.annotation:
                annotations.append(node.args.kwarg.annotation)
            for ann in annotations:
                for sub in ast.walk(ann):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        used.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sub.value))
        elif isinstance(node, ast.AnnAssign):
            if (
                isinstance(node.target, ast.Name)
                and node.target.id == "__all__"
                and node.value is not None
            ):
                for sub in ast.walk(node.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        used.add(sub.value)
            for sub in ast.walk(node.annotation):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    used.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sub.value))
        elif isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                for sub in ast.walk(node.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        used.add(sub.value)
        elif isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "__all__":
                for sub in ast.walk(node.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        used.add(sub.value)
    return used


class TestArchitectureAudit(unittest.TestCase):
    """Audita fronteras de capas, higiene de código y desacoplamiento de IA."""

    def test_layer_import_boundaries(self) -> None:
        stdlib = sys.stdlib_module_names
        violations: list[str] = []

        for py_file in _iter_python_files(SRC_DIR):
            layer = _layer_for_file(py_file)
            if layer is None:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = py_file.relative_to(PROJECT_ROOT)

            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for top, sub in _resolve_import_targets(node, py_file):
                    if layer == "domain":
                        if top == "src":
                            if sub and sub != "domain":
                                violations.append(f"{rel}:{node.lineno} domain importa src.{sub}")
                        elif top not in stdlib:
                            violations.append(f"{rel}:{node.lineno} domain importa externo '{top}'")
                    elif layer == "application":
                        if top == "src" and sub in {"infrastructure", "presentation"}:
                            violations.append(f"{rel}:{node.lineno} application importa src.{sub}")
                        elif top in FORBIDDEN_EXTERNAL_APPLICATION:
                            violations.append(f"{rel}:{node.lineno} application importa '{top}'")
                    elif layer == "infrastructure":
                        if top == "src" and sub in {"application", "presentation"}:
                            violations.append(f"{rel}:{node.lineno} infrastructure importa src.{sub}")
                        elif top in FORBIDDEN_EXTERNAL_INFRASTRUCTURE:
                            violations.append(f"{rel}:{node.lineno} infrastructure importa '{top}'")
                    elif layer == "presentation":
                        if top == "src" and sub == "infrastructure":
                            violations.append(f"{rel}:{node.lineno} presentation importa src.infrastructure")
                        elif top in FORBIDDEN_EXTERNAL_PRESENTATION:
                            violations.append(f"{rel}:{node.lineno} presentation importa '{top}'")

        self.assertEqual([], violations, "Violaciones de capas detectadas:\n" + "\n".join(violations))

    def test_no_unused_imports_in_src_and_main(self) -> None:
        targets = [p for p in _iter_python_files(SRC_DIR) if p.name != "__init__.py"]
        main_py = PROJECT_ROOT / "main.py"
        if main_py.exists():
            targets.append(main_py)

        unused: list[str] = []
        for py_file in targets:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            used = _collect_used_names(tree)
            rel = py_file.relative_to(PROJECT_ROOT)
            for lineno, name in _collect_imports(tree):
                if name.startswith("_"):
                    continue
                if name not in used:
                    unused.append(f"{rel}:{lineno} import sin usar '{name}'")

        self.assertEqual([], unused, "Imports sin usar detectados:\n" + "\n".join(unused))

    def test_no_print_outside_presentation(self) -> None:
        restricted_layers = {"domain", "application", "infrastructure"}
        violations: list[str] = []

        for py_file in _iter_python_files(SRC_DIR):
            layer = _layer_for_file(py_file)
            if layer not in restricted_layers:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = py_file.relative_to(PROJECT_ROOT)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "print"
                ):
                    violations.append(f"{rel}:{node.lineno} uso prohibido de print() en {layer}")

        self.assertEqual([], violations, "Uso de print() fuera de presentation:\n" + "\n".join(violations))

    def test_no_silent_except_blocks(self) -> None:
        targets = _iter_python_files(SRC_DIR)
        main_py = PROJECT_ROOT / "main.py"
        if main_py.exists():
            targets.append(main_py)

        violations: list[str] = []
        for py_file in targets:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = py_file.relative_to(PROJECT_ROOT)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.ExceptHandler)
                    and node.body
                    and all(_is_noop_stmt(stmt) for stmt in node.body)
                ):
                    violations.append(f"{rel}:{node.lineno} bloque except silencioso (pass/...)")

        self.assertEqual([], violations, "Bloques except silenciosos detectados:\n" + "\n".join(violations))

    def test_zero_ai_harness_references_in_product_files(self) -> None:
        candidate_files = _iter_product_text_files()

        findings: list[str] = []
        for path in candidate_files:
            if path.resolve() in {
                SELF_PATH,
                (PROJECT_ROOT / "tests" / "test_architecture_audit.py").resolve(),
            }:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            rel = path.relative_to(PROJECT_ROOT)
            for pattern in AI_REFERENCE_PATTERNS:
                if pattern in content:
                    findings.append(f"{rel} contiene referencia prohibida a '{pattern}'")

        self.assertEqual([], findings, "Acoplamiento con archivos de IA:\n" + "\n".join(findings))

    def test_no_hardcoded_secrets_in_product_files(self) -> None:
        candidate_files = _iter_product_text_files()

        findings: list[str] = []
        for path in candidate_files:
            if path.resolve() in {
                SELF_PATH,
                (PROJECT_ROOT / "tests" / "test_architecture_audit.py").resolve(),
            }:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            rel = path.relative_to(PROJECT_ROOT)
            for regex in SECRET_PATTERNS:
                if regex.search(content):
                    findings.append(f"{rel} coincide con patrón de secreto '{regex.pattern}'")

        self.assertEqual([], findings, "Posibles secretos en código:\n" + "\n".join(findings))


if __name__ == "__main__":
    unittest.main()

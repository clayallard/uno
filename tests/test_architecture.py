"""Static checks for the package boundaries that protect headless use."""

import ast
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).parents[1] / "src" / "uno"


def _trees(directory: Path) -> tuple[ast.AST, ...]:
    return tuple(
        ast.parse(path.read_text(), filename=str(path))
        for path in sorted(directory.glob("*.py"))
    )


def test_engine_has_no_third_party_imports() -> None:
    unexpected: set[str] = set()
    for tree in _trees(PACKAGE_ROOT / "engine"):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                unexpected.update(
                    alias.name.split(".", maxsplit=1)[0]
                    for alias in node.names
                    if alias.name.split(".", maxsplit=1)[0]
                    not in sys.stdlib_module_names
                )
            elif (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and node.module is not None
                and node.module.split(".", maxsplit=1)[0]
                not in sys.stdlib_module_names
            ):
                unexpected.add(node.module)

    assert unexpected == set()


def test_bots_cannot_import_complete_game_state() -> None:
    imported_names = {
        alias.name
        for tree in _trees(PACKAGE_ROOT / "bots")
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }

    assert "GameState" not in imported_names

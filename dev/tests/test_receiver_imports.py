"""받는 분 PC 에 없는 패키지를 앱이 가져오지 않는지 본다.

개발 컴퓨터에는 시험 도구에 딸려 온 패키지가 있어 앱이 돌아가지만, 배포본에는
``requirements.txt`` 와 거기에 딸린 것만 있다.
"""
from __future__ import annotations

import ast
import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


# 있으면 쓰는 것 — 없으면 NumPy 로 간다(embedding_index 가 hnswlib_available() 로 가른다)
OPTIONAL = {"hnswlib"}


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _receiver_dists() -> set[str]:
    todo = [re.split(r"[<>=!~;\[ ]", line.strip())[0]
            for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]
    got: set[str] = set()
    while todo:
        name = _norm(todo.pop())
        if not name or name in got:
            continue
        got.add(name)
        try:
            needs = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        todo += [re.split(r"[<>=!~;\[ (]", r)[0] for r in needs if "extra ==" not in r]
    return got


def _imported(path: Path) -> set[str]:
    out: set[str] = set()
    tree = ast.parse(path.read_text(encoding="utf-8"))
    optional = {id(n) for t in ast.walk(tree) if isinstance(t, ast.Try) and t.handlers      # 없으면 다른 길로 가는 것
                for stmt in t.body for n in ast.walk(stmt)}
    for node in ast.walk(tree):
        if id(node) in optional:
            continue
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module.split(".")[0])
    return out


def test_app_imports_only_what_the_receiver_has():
    have = _receiver_dists()
    ours = {"aoi_verification", "main"}
    owners = metadata.packages_distributions()
    missing = {}
    for path in [ROOT / "main.py", *(ROOT / "aoi_verification").rglob("*.py")]:
        for mod in _imported(path) - set(sys.stdlib_module_names) - ours - OPTIONAL:
            if not {_norm(d) for d in owners.get(mod, [])} & have:
                missing.setdefault(mod, path.relative_to(ROOT).as_posix())
    assert not missing, f"받는 분 PC 에 없는 것을 가져옵니다: {missing}"

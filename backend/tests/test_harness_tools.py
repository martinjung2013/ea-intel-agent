"""하네스 도구 시험 (DEC-43): Prod 주석 제거 빌드, 흐름 주석 규칙.

- Prod 소스에는 주석·docstring이 없어야 한다(사용자 결정). DEV·STG 소스(원본)에는 흐름 주석을 둔다.
- 제거 전후 구문 트리(docstring 제외)가 같아야 한다 — 동작이 바뀌지 않았다는 기계적 증거.
- 흐름 주석: 모듈 docstring에 '흐름'(입력 → 처리 → 출력), 모든 함수에 docstring. 기존 누락은 baseline에서만 줄인다.
"""
import importlib.util
import io
import json
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


strip = _load("strip_comments")
flow = _load("flow_doc_check")

SAMPLE = '''"""모듈 설명.

흐름: 입력 → 처리 → 출력
"""
import os  # 주석


def f(x):
    """함수 설명."""
    # 단계 1: 더한다
    return x + 1  # 끝


class C:
    """클래스."""

    def g(self):
        """docstring만 있는 함수."""


s = "# 문자열 안의 샵은 주석이 아니다"
'''


def _has_comment(src: str) -> bool:
    return any(t.type == tokenize.COMMENT for t in tokenize.generate_tokens(io.StringIO(src).readline))


def test_strip_removes_all_comments_and_docstrings():
    out = strip.strip_source(SAMPLE)
    assert not _has_comment(out)
    assert "모듈 설명" not in out and "함수 설명" not in out and "docstring만" not in out
    assert "# 문자열 안의 샵은 주석이 아니다" in out  # 문자열 값은 그대로
    ns: dict = {}
    exec(compile(out, "<prod>", "exec"), ns)  # noqa: S102 - 시험용 고정 표본
    assert ns["f"](1) == 2 and ns["C"]().g() is None


def test_strip_is_ast_equivalent_and_rejects_mismatch():
    out = strip.strip_source(SAMPLE)
    assert strip.equivalent(SAMPLE, out)
    assert not strip.equivalent(SAMPLE, out.replace("x + 1", "x + 2"))


def test_strip_tree_copies_and_verifies(tmp_path):
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "a.py").write_text(SAMPLE, encoding="utf-8")
    (src / "data.csv").write_text("a,b\n", encoding="utf-8")
    out = tmp_path / "out"
    report = strip.strip_tree(tmp_path / "src", out)
    assert report["files"] == 1 and report["comments_left"] == 0
    assert (out / "pkg" / "data.csv").read_text(encoding="utf-8") == "a,b\n"
    assert not _has_comment((out / "pkg" / "a.py").read_text(encoding="utf-8"))


def test_flow_check_detects_missing_items():
    bad = "import os\n\ndef f():\n    return 1\n"
    assert set(flow.check_source("m.py", bad)) == {"m.py::module-flow", "m.py::f"}
    assert flow.check_source("m.py", SAMPLE) == []


def test_flow_rule_no_new_gaps_and_baseline_only_shrinks():
    current = set(flow.scan(ROOT))
    baseline = set(json.loads((ROOT / "tools" / "flow_doc_baseline.json").read_text(encoding="utf-8")))
    new = sorted(current - baseline)
    assert not new, f"흐름 주석이 없는 새 코드(baseline에 없음): {new[:10]}"
    fixed = sorted(baseline - current)
    assert not fixed, f"고쳐진 항목을 baseline에서 지운다(python tools/flow_doc_check.py --shrink): {fixed[:10]}"


@pytest.mark.parametrize("name", ["backend/Dockerfile", "mcp_server/Dockerfile"])
def test_dockerfiles_strip_for_prod_and_copy_all_modules(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "ARG BUILD_PROFILE" in text and "strip_comments.py" in text
    if name.startswith("mcp_server"):
        assert "entra_auth.py" in text  # Entra 모드 모듈 누락 방지

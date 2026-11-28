"""흐름 주석 규칙 검사기 (DEC-43: DEV·STG 원본 소스는 진행 흐름을 주석으로 확인할 수 있어야 한다).

흐름: 대상 파일 수집(backend/app, mcp_server 비시험 파일, tools, e2e) → 파일마다 구문 분석
      → [모듈 docstring에 '흐름' 단어가 있는가, 모든 함수·메서드에 docstring이 있는가] → 누락 항목 목록
      → baseline(tools/flow_doc_baseline.json)과 비교: 새 누락은 실패, 고친 항목은 baseline에서 지워야 통과(줄이기만 가능)

  python tools/flow_doc_check.py            # 검사(새 누락·지울 항목이 있으면 종료 코드 1)
  python tools/flow_doc_check.py --shrink   # 고친 항목만 baseline에서 지운다(추가는 하지 않는다)
"""
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tools" / "flow_doc_baseline.json"
GLOBS = ["backend/app/**/*.py", "mcp_server/*.py", "tools/*.py", "e2e/*.py"]


def check_source(rel: str, src: str) -> list[str]:
    """한 파일의 누락 항목: `<경로>::module-flow`, `<경로>::<함수 경로>`."""
    tree = ast.parse(src)
    missing = [] if "흐름" in (ast.get_docstring(tree) or "") else [f"{rel}::module-flow"]

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                if not ast.get_docstring(child):
                    missing.append(f"{rel}::{name}")
                visit(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")

    visit(tree, "")
    return missing


def targets(root: Path) -> list[Path]:
    """검사 대상: 시험 파일(test_*)·캐시 제외."""
    files = {p for g in GLOBS for p in root.glob(g) if not p.name.startswith("test_") and "__pycache__" not in p.parts}
    return sorted(files)


def scan(root: Path = ROOT) -> list[str]:
    """저장소 전체 누락 항목."""
    out: list[str] = []
    for p in targets(root):
        out += check_source(p.relative_to(root).as_posix(), p.read_text(encoding="utf-8"))
    return out


def main(argv: list[str]) -> int:
    """검사 또는 baseline 축소."""
    current = set(scan())
    baseline = set(json.loads(BASELINE.read_text(encoding="utf-8"))) if BASELINE.exists() else set()
    if "--shrink" in argv:
        BASELINE.write_bytes((json.dumps(sorted(baseline & current), ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        print(f"baseline {len(baseline)} → {len(baseline & current)}")
        return 0
    new, fixed = sorted(current - baseline), sorted(baseline - current)
    for item in new:
        print(f"누락(새 코드): {item}")
    if fixed:
        print(f"고친 항목 {len(fixed)}건 — --shrink로 baseline에서 지운다")
    print(f"flow_doc_check: 누락 {len(current)} (baseline {len(baseline)}), 새 누락 {len(new)}")
    return 1 if new or fixed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

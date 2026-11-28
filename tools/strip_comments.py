"""Prod 빌드용 주석·docstring 제거기 (DEC-43: Prod 소스에는 주석을 두지 않는다).

흐름: 원본 디렉터리 → .py 파일마다 [구문 분석 → docstring 노드 제거 → ast.unparse(주석은 구문 트리에 없어 자동 제거)
      → 제거 전후 구문 트리 동등 검사(docstring 제외)] → 출력 디렉터리. .py가 아닌 파일은 그대로 복사한다.
      동등하지 않거나 주석이 남은 파일이 하나라도 있으면 종료 코드 1로 빌드를 멈춘다.

  python tools/strip_comments.py <원본 디렉터리> <출력 디렉터리>
"""
import ast
import io
import json
import shutil
import sys
import tokenize
from pathlib import Path
from typing import Any


def _drop_docstrings(tree: ast.AST) -> ast.AST:
    """모듈·클래스·함수 본문 첫 문장이 문자열 상수면 지운다. 본문이 비면 `pass`를 넣는다."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                body.pop(0)
                if not body and not isinstance(node, ast.Module):
                    body.append(ast.Pass())
    return tree


def strip_source(src: str) -> str:
    """원본 소스 → 주석·docstring 없는 소스."""
    return ast.unparse(_drop_docstrings(ast.parse(src))) + "\n"


def equivalent(original: str, stripped: str) -> bool:
    """docstring을 뺀 원본 구문 트리와 결과 구문 트리가 같은가(위치 정보 제외)."""
    a = ast.dump(_drop_docstrings(ast.parse(original)), include_attributes=False)
    b = ast.dump(ast.parse(stripped), include_attributes=False)
    return a == b


def comment_count(src: str) -> int:
    """토큰 기준 주석 개수(문자열 안의 '#'은 세지 않는다)."""
    return sum(1 for t in tokenize.generate_tokens(io.StringIO(src).readline) if t.type == tokenize.COMMENT)


def strip_tree(src_dir: Path, out_dir: Path) -> dict[str, Any]:
    """디렉터리 전체 처리. 결과 요약을 돌려주고, 실패 파일이 있으면 ValueError."""
    src_dir, out_dir = Path(src_dir), Path(out_dir)
    failed: list[str] = []
    files = comments_left = 0
    for path in sorted(src_dir.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(src_dir)
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix != ".py":
            shutil.copy2(path, dst)
            continue
        original = path.read_text(encoding="utf-8")
        stripped = strip_source(original)
        left = comment_count(stripped)
        if not equivalent(original, stripped) or left:
            failed.append(str(rel))
        files += 1
        comments_left += left
        dst.write_bytes(stripped.encode("utf-8"))
    if failed:
        raise ValueError(f"주석 제거 검증 실패: {failed}")
    return {"files": files, "comments_left": comments_left, "failed": failed}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("사용법: python strip_comments.py <원본 디렉터리> <출력 디렉터리>")
    try:
        print(json.dumps(strip_tree(Path(sys.argv[1]), Path(sys.argv[2])), ensure_ascii=False))
    except ValueError as e:
        sys.exit(str(e))

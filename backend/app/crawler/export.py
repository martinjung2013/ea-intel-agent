"""CSV/JSON 내보내기. 영상 요구: '1열 기사 제목, 2열 원문 링크' + 타임스탬프 옵션."""
import csv
import io
import json
from datetime import datetime
from pathlib import Path

from app.config import get_settings

_FORMULA_PREFIX = ("=", "+", "-", "@", chr(9), chr(13))  # tab, CR


def _safe_cell(v):
    """CSV/엑셀 수식 주입(CSV injection) 방지: 수식 시작 문자로 시작하면 작은따옴표를 붙인다."""
    if isinstance(v, str) and v.startswith(_FORMULA_PREFIX):
        return "'" + v
    return v


def to_csv(rows: list[dict], columns: list[str], include_timestamp: bool, collected_at: datetime | None = None) -> str:
    buf = io.StringIO()
    cols = columns + (["collected_at"] if include_timestamp else [])
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    ts = (collected_at or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    for r in rows:
        w.writerow({k: _safe_cell(v) for k, v in {**r, **({"collected_at": ts} if include_timestamp else {})}.items()})
    return buf.getvalue()


def save_export(job_id: str, rows: list[dict], columns: list[str], include_timestamp: bool, fmt: str = "csv") -> str:
    out_dir = Path(get_settings().export_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"crawl_{job_id}_{stamp}.{fmt}"
    if fmt == "json":
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        # Excel 한글 호환을 위해 utf-8-sig(BOM) 사용 — 다운로드 파일에 한정
        path.write_text(to_csv(rows, columns, include_timestamp), encoding="utf-8-sig")
    return str(path)

"""수집 허용 도메인 기본 목록 검사 (DEC-42, FR-47).

docker-compose.yml의 `CRAWLER_ALLOWED_DOMAINS` 기본값이 단일 원천이다. `.env`에 값을 넣으면 그 값이 우선한다.
- 모든 항목은 `docs/02_분석/03_수집대상_및_법적검토.md` §4 허용 도메인 표에 근거(robots·이용조건)와 함께 있어야 한다.
- 정확한 호스트명만 쓴다(`go.kr`처럼 넓은 접미사 금지 — 정책은 접미사 일치이므로 하위 도메인 전체가 열린다).
- 검토에서 제외한 도메인(robots 거부·이용조건 미확인·포털·언론)은 들어가면 안 된다.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXCLUDED = {"www.bok.or.kr", "bok.or.kr", "www.seoul.go.kr", "seoul.go.kr", "www.hf.go.kr", "www.lh.or.kr",
            "www.khug.or.kr", "naver.com", "land.naver.com", "new.land.naver.com", "karhanbang.com", "daum.net"}


def default_allowlist() -> list[str]:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    m = re.search(r"CRAWLER_ALLOWED_DOMAINS:\s*\$\{CRAWLER_ALLOWED_DOMAINS:-([^}]*)\}", compose)
    assert m, "docker-compose.yml에 CRAWLER_ALLOWED_DOMAINS 기본값이 없다"
    return [d.strip() for d in m.group(1).split(",") if d.strip()]


def test_default_allowlist_is_not_empty_and_exact_hosts():
    hosts = default_allowlist()
    assert hosts, "기본 허용목록이 비어 있다 — 비면 모든 수집이 거부된다"
    for h in hosts:
        assert h == h.lower() and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+){2,}", h), f"정확한 호스트명이 아니다: {h}"


def test_default_allowlist_excludes_reviewed_out_domains():
    assert not set(default_allowlist()) & EXCLUDED


def test_every_allowed_host_is_documented_with_evidence():
    doc = (ROOT / "docs" / "02_분석" / "03_수집대상_및_법적검토.md").read_text(encoding="utf-8")
    section = doc.split("## 4. 수집 허용 도메인", 1)
    assert len(section) == 2, "검토서에 '## 4. 수집 허용 도메인' 절이 없다"
    rows = {m.group(1): m.group(0) for m in re.finditer(r"^\| `([a-z0-9.-]+)` \|.*$", section[1], re.MULTILINE)}
    for h in default_allowlist():
        assert h in rows, f"검토서 표에 없는 허용 도메인: {h}"
        assert "robots" in rows[h] and "E" in rows[h], f"근거(robots·등급)가 없는 행: {h}"

"""공식 실거래가 동기화·통계·질의 해석.

수치 답변 원칙: 가격 질문에서 지역을 인식하면 공식 실거래 통계를 1순위 근거로 쓰고, 기사 수치는 보조·교차검증에만 쓴다.
"""
import re
import statistics
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import and_, func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import OfficialTrade
from app.official.molit import fetch_month
from app.official.regions import CODE_TO_NAME, find_district, resolve

PRICE_INTENT = re.compile(r"가격|시세|매매가|실거래|얼마|평균|중위|거래가|집값|아파트값|최고가|최저가")
_AREA = re.compile(r"(\d{2,3}(?:\.\d+)?)\s*(?:㎡|m2|제곱미터)")
_YM = re.compile(r"(?:(\d{4})\s*년\s*)?(\d{1,2})\s*월")
SOURCE_URL = "https://rt.molit.go.kr/"


def format_won(won: int) -> str:
    """2450000000 → '24억 5,000만원' (facts.numbers_in이 다시 같은 값으로 해석하는 표기)."""
    man = won // 10_000
    eok, rest = divmod(man, 10_000)
    if eok and rest:
        return f"{eok}억 {rest:,}만원"
    if eok:
        return f"{eok}억원"
    return f"{rest:,}만원"


def months_back(n: int, today: date | None = None) -> list[str]:
    t = today or datetime.now(UTC).date()
    y, m = t.year, t.month
    out = []
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


async def sync(districts: list[str] | None = None, months: list[str] | None = None) -> dict:
    """지정 지역·월을 가져와 멱등 저장(유니크 키 중복은 건너뜀)."""
    s = get_settings()
    names = districts or [d.strip() for d in s.official_sync_districts.split(",") if d.strip()] or ["서울"]
    months = months or months_back(s.official_months_back)
    codes: list[str] = []
    errors: list[str] = []
    for name in names:  # 조회 단위·시 그룹·시도 그룹 모두 허용 → 조회 단위 코드로 확장
        found = resolve(name)
        if not found:
            errors.append(f"알 수 없는 지역: {name}")
        codes += [c for c in found if c not in codes]
    stats = {"districts": len(codes), "months": months, "fetched": 0, "inserted": 0, "errors": errors}
    for code in codes:
        name = CODE_TO_NAME[code]
        for ym in months:
            try:
                rows = await fetch_month(code, ym)
            except Exception as e:
                stats["errors"].append(f"{name} {ym}: {e}")
                continue
            stats["fetched"] += len(rows)
            async with SessionLocal() as db:
                for r in rows:
                    r["lawd_cd"] = r["lawd_cd"] or code
                    exists = await db.scalar(select(OfficialTrade.id).where(and_(
                        OfficialTrade.lawd_cd == r["lawd_cd"], OfficialTrade.apt_nm == r["apt_nm"],
                        OfficialTrade.umd_nm == r["umd_nm"], OfficialTrade.area_m2 == r["area_m2"],
                        OfficialTrade.floor == r["floor"], OfficialTrade.deal_date == r["deal_date"],
                        OfficialTrade.price_won == r["price_won"])))
                    if exists:
                        # 해제 여부는 사후 갱신될 수 있으므로 반영
                        if r["cancelled"]:
                            row = await db.get(OfficialTrade, exists)
                            row.cancelled = True
                        continue
                    db.add(OfficialTrade(**r))
                    stats["inserted"] += 1
                await db.commit()
    return stats


@dataclass
class OfficialQuery:
    district: str
    lawd_cds: list[str]  # 조회 단위 코드들(시·시도 그룹이면 여러 개)
    umd: str | None = None
    apt: str | None = None
    area: float | None = None
    month: str | None = None  # YYYYMM
    notes: list[str] = field(default_factory=list)


async def parse_question(question: str) -> OfficialQuery | None:
    """가격 의도 + 지역이 있을 때만 공식 질의로 본다."""
    if not PRICE_INTENT.search(question):
        return None
    district = find_district(question)
    if not district:
        return None
    q = OfficialQuery(district=district, lawd_cds=resolve(district))
    async with SessionLocal() as db:
        in_scope = OfficialTrade.lawd_cd.in_(q.lawd_cds)
        umds = (await db.scalars(select(OfficialTrade.umd_nm).where(in_scope).distinct())).all()
        apts = (await db.scalars(select(OfficialTrade.apt_nm).where(in_scope).distinct())).all()
    q.umd = max((u for u in umds if u and u in question), key=len, default=None)
    q.apt = max((a for a in apts if a and len(a) >= 2 and a in question), key=len, default=None)
    if m := _AREA.search(question):
        q.area = float(m.group(1))
    if m := _YM.search(question):
        y = int(m.group(1)) if m.group(1) else datetime.now(UTC).year
        q.month = f"{y}{int(m.group(2)):02d}"
    return q


async def stats_for(q: OfficialQuery, months: int | None = None) -> dict | None:
    s = get_settings()
    conds = [OfficialTrade.lawd_cd.in_(q.lawd_cds), OfficialTrade.cancelled.is_(False)]
    if q.umd:
        conds.append(OfficialTrade.umd_nm == q.umd)
    if q.apt:
        conds.append(OfficialTrade.apt_nm == q.apt)
    if q.area:
        conds += [OfficialTrade.area_m2 >= q.area - 3, OfficialTrade.area_m2 <= q.area + 3]  # 전용면적 ±3㎡
    if q.month:
        y, m = int(q.month[:4]), int(q.month[4:])
        start = date(y, m, 1)
        end = date(y + (m == 12), m % 12 + 1, 1)
        conds += [OfficialTrade.deal_date >= start, OfficialTrade.deal_date < end]
    else:  # 최근 N개월(데이터 내 최신 거래일 기준)
        async with SessionLocal() as db:
            latest = await db.scalar(select(func.max(OfficialTrade.deal_date)).where(*conds))
        if latest is None:
            return None
        n = months or s.official_months_back
        y, m = latest.year, latest.month - (n - 1)
        while m <= 0:
            y, m = y - 1, m + 12
        conds.append(OfficialTrade.deal_date >= date(y, m, 1))
    async with SessionLocal() as db:
        rows = list((await db.scalars(select(OfficialTrade).where(*conds).order_by(OfficialTrade.deal_date.desc()))).all())
    if not rows:
        return None
    prices = [r.price_won for r in rows]
    return {
        "count": len(rows), "median": int(statistics.median(prices)), "mean": int(statistics.fmean(prices)),
        "min": min(prices), "max": max(prices),
        "period": f"{rows[-1].deal_date.isoformat()}~{rows[0].deal_date.isoformat()}",
        "latest": [{"apt": r.apt_nm, "umd": r.umd_nm, "area": r.area_m2, "floor": r.floor,
                    "price": r.price_won, "date": r.deal_date.isoformat()} for r in rows[:5]],
    }


def scope_label(q: OfficialQuery) -> str:
    parts = [q.district.replace("세종 세종시", "세종시").replace("전남광주 ", "전남광주통합특별시 ")]
    if q.umd:
        parts.append(q.umd)
    if q.apt:
        parts.append(q.apt)
    if q.area:
        parts.append(f"전용 {q.area:g}㎡ 내외")
    return " ".join(parts)


def evidence_text(q: OfficialQuery, st: dict) -> str:
    """공식 근거 블록(답변 근거·검증 컨텍스트로 사용)."""
    latest = "; ".join(f"{x['date']} {x['umd']} {x['apt']} {x['area']:g}㎡ {x['floor']}층 {format_won(x['price'])}"
                       for x in st["latest"][:3])
    return (f"[국토교통부 아파트 매매 실거래가] {scope_label(q)} {st['period']} 매매 {st['count']}건(해제 거래 제외): "
            f"중위 {format_won(st['median'])}, 평균 {format_won(st['mean'])}, 최저 {format_won(st['min'])}, "
            f"최고 {format_won(st['max'])}. 최근 거래: {latest}")


def answer_sentence(q: OfficialQuery, st: dict) -> str:
    return (f"국토교통부 실거래가 기준 {scope_label(q)} 아파트 매매는 {st['period']} 기간 {st['count']}건이며, "
            f"중위 {format_won(st['median'])}(최저 {format_won(st['min'])}~최고 {format_won(st['max'])})입니다.")


async def summary() -> dict:
    s = get_settings()
    async with SessionLocal() as db:
        rows = (await db.execute(select(OfficialTrade.lawd_cd, func.count(), func.max(OfficialTrade.deal_date),
                                        func.max(OfficialTrade.fetched_at)).group_by(OfficialTrade.lawd_cd))).all()
    from app.official.lawd_codes import SOURCE as LAWD_SOURCE

    return {"key_configured": bool(s.data_go_kr_service_key), "source": SOURCE_URL, "lawd_source": LAWD_SOURCE,
            "districts": [{"district": CODE_TO_NAME.get(c, c), "lawd_cd": c, "trades": n,
                           "latest_deal": d.isoformat() if d else None, "fetched_at": f} for c, n, d, f in rows]}


async def handle_sync_requested(payload: dict) -> None:
    import logging

    stats = await sync(payload.get("districts"), payload.get("months"))
    logging.getLogger(__name__).info("official sync: inserted=%s fetched=%s errors=%s",
                                     stats["inserted"], stats["fetched"], len(stats["errors"]))

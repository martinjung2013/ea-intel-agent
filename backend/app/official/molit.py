"""국토교통부 아파트 매매 실거래가 상세 자료 API 클라이언트(공공데이터포털 15126468).

명세(공공데이터포털 내장 Swagger로 확인):
  GET https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev
  요청: serviceKey, LAWD_CD(법정동코드 앞5자리), DEAL_YMD(YYYYMM), pageNo, numOfRows  /  응답: XML
  항목: sggCd, umdNm, aptNm, jibun, excluUseAr(전용면적), dealYear, dealMonth, dealDay,
        dealAmount(거래금액, 만원, '82,500' 형식), floor, buildYear, aptSeq, cdealType(해제여부), dealingGbn …
인증키는 DATA_GO_KR_SERVICE_KEY(디코딩 키) 환경변수로만 받는다. 로그에 키·키가 포함된 URL을 남기지 않는다.
"""
import logging
import xml.etree.ElementTree as ET
from datetime import date

import httpx

from app.config import get_settings
from app.crawler.policy import check_target

log = logging.getLogger(__name__)
OK_CODES = {"00", "000"}


class OfficialApiError(Exception):
    pass


def _safe_parse(xml_text: str) -> ET.Element:
    # 외부 엔티티·DTD 거부(XXE·엔티티 확장 공격 방지) — 정상 응답에는 DOCTYPE이 없다
    head = xml_text[:2000].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise OfficialApiError("허용되지 않는 XML(DOCTYPE/ENTITY)")
    return ET.fromstring(xml_text)


def _t(item: ET.Element, tag: str) -> str:
    el = item.find(tag)
    return (el.text or "").strip() if el is not None and el.text else ""


def parse_trades(xml_text: str) -> tuple[list[dict], int]:
    root = _safe_parse(xml_text)
    auth = root.find(".//returnAuthMsg")
    if auth is not None:  # 공공데이터포털 게이트웨이 오류 형식(인증키 미등록 등)
        raise OfficialApiError(f"인증/게이트웨이 오류: {(auth.text or '').strip()}")
    code = (root.findtext(".//header/resultCode") or "").strip()
    if code and code not in OK_CODES:
        raise OfficialApiError(f"API 오류 {code}: {(root.findtext('.//header/resultMsg') or '').strip()}")
    total = int((root.findtext(".//body/totalCount") or "0").strip() or 0)
    rows = []
    for it in root.iter("item"):
        try:
            amount_man = int(_t(it, "dealAmount").replace(",", ""))
            d = date(int(_t(it, "dealYear")), int(_t(it, "dealMonth")), int(_t(it, "dealDay")))
        except ValueError:
            continue  # 필수 수치 결측 행은 버린다(품질 게이트)
        rows.append({
            "lawd_cd": _t(it, "sggCd"),
            "umd_nm": _t(it, "umdNm"),
            "apt_nm": _t(it, "aptNm"),
            "apt_seq": _t(it, "aptSeq") or None,
            "area_m2": float(_t(it, "excluUseAr") or 0),
            "floor": int(_t(it, "floor") or 0) if _t(it, "floor").lstrip("-").isdigit() else None,
            "price_won": amount_man * 10_000,
            "deal_date": d,
            "build_year": int(_t(it, "buildYear")) if _t(it, "buildYear").isdigit() else None,
            "cancelled": _t(it, "cdealType").upper() == "O",
            "dealing_gbn": _t(it, "dealingGbn") or None,
        })
    return rows, total


async def fetch_month(lawd_cd: str, deal_ymd: str, page_size: int = 1000) -> list[dict]:
    s = get_settings()
    if not s.data_go_kr_service_key:
        raise OfficialApiError("DATA_GO_KR_SERVICE_KEY가 설정되지 않았습니다")
    await check_target(s.molit_api_url)  # 허용 도메인·내부망 정책(공식 API이므로 robots 대상 아님)
    out: list[dict] = []
    page = 1
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": s.crawler_user_agent}) as c:
        while True:
            params = {"serviceKey": s.data_go_kr_service_key, "LAWD_CD": lawd_cd, "DEAL_YMD": deal_ymd,
                      "pageNo": page, "numOfRows": page_size}
            try:
                r = await c.get(s.molit_api_url, params=params)
                r.raise_for_status()
            except httpx.HTTPError as e:  # URL에 키가 있으므로 예외 유형만 노출
                raise OfficialApiError(f"요청 실패({type(e).__name__})") from None
            rows, total = parse_trades(r.text)
            out += rows
            if page * page_size >= total or not rows:
                return out
            page += 1

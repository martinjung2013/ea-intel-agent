"""테스트 공통 설정: 격리된 SQLite DB, 인메모리 버스/캐시, LLM 비활성, 로컬 픽스처 웹서버."""
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_tmp = tempfile.mkdtemp(prefix="eaintel_")
os.environ.update({
    "DATABASE_URL": f"sqlite+aiosqlite:///{Path(_tmp, 'test.db').as_posix()}",
    "EXPORT_DIR": str(Path(_tmp, "exports")),
    "REDIS_URL": "", "KAFKA_BOOTSTRAP": "", "ANTHROPIC_API_KEY": "", "API_KEY": "",
    "CRAWLER_MIN_INTERVAL_SEC": "0", "CRAWLER_RESPECT_ROBOTS": "true",
    "CRAWLER_BLOCK_PRIVATE_IPS": "false",  # 픽스처 서버가 127.0.0.1이므로 테스트에서만 해제
    "CRAWLER_ALLOWED_DOMAINS": "127.0.0.1",  # 허용목록이 비면 수집 거부(DEC-42) — 픽스처 서버만 허용
    # 테스트 전용 계정(임시 SQLite에만 존재, 실제 비밀 아님)
    "AUTH_REQUIRED": "true", "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "test-only-Passw0rd!",
})
ADMIN = ("admin", "test-only-Passw0rd!")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

TITLES = [
    "국회 산업위, 플랫폼 규제 개정안 발의… 과징금 상향 논란",
    "미중 관세 갈등 심화로 반도체 공급망 우려 확대",
    "산업부 장관, 수출 지원 대책 발표… 업계 기대감",
    "해외축구 프리미어리그 주말 경기 결과 정리",
    "EU 공급망 실사법 시행 앞두고 국내 기업 대응 분주",
]


RE_TITLES = [
    "서울 아파트 전세 가격 상승세… 재건축 기대감 확대",
    "정부, 주택담보대출 DSR 규제 강화 발표",
    "해외축구 주말 경기 결과",
]


# 부동산 RAG 픽스처: 제목 + 요약(수치·지역 포함)
RE_NEWS = [
    ("서울 강남구 아파트 매매가 25억 돌파… 재건축 단지 강세",
     "서울 강남구 대치동 재건축 아파트 전용 84㎡가 25억원에 매매 거래됐다. 직전 최고가보다 1억 2,000만원 높다."),
    ("정부, 주택담보대출 DSR 규제 강화… 스트레스 금리 1.5% 적용",
     "금융위원회는 주택담보대출에 스트레스 DSR 3단계를 도입해 가산금리 1.5%를 적용한다고 밝혔다."),
    ("경기 수원시 전세 가격 3주 연속 상승",
     "경기 수원시 아파트 전세 가격이 3주 연속 올랐다. 주간 상승률은 0.12%로 집계됐다."),
    ("부산 해운대구 미분양 주택 1,200가구로 증가",
     "부산 해운대구 미분양 주택이 1,200가구로 늘었다. 분양 시장 위축이 이어지고 있다."),
    ("종합부동산세 공시가격 현실화율 69% 동결",
     "국토교통부는 내년 공시가격 현실화율을 69%로 동결한다고 발표했다. 종부세 부담은 소폭 줄어든다."),
    ("인천 송도 청약 경쟁률 32대 1 기록",
     "인천 연수구 송도국제도시 신규 분양 단지 청약 경쟁률이 평균 32대 1을 기록했다."),
    ("서울 아파트 월세 비중 역대 최고",
     "서울 아파트 임대차 거래에서 월세 비중이 45%로 역대 최고를 기록했다. 전세 대출 금리 상승 영향이다."),
    ("짧음", "x"),
]


# 국토교통부 실거래가 API 모의 데이터(공식 명세 필드명). (아파트, 동, 면적, 층, 금액(만원), 연, 월, 일, 해제)
MOLIT = {
    ("11680", "202610"): [("은마", "대치동", "84.43", "8", "245,000", "2026", "10", "3", ""),
                          ("은마", "대치동", "84.43", "12", "250,000", "2026", "10", "15", ""),
                          ("은마", "대치동", "76.79", "3", "238,000", "2026", "10", "21", ""),
                          ("은마", "대치동", "84.43", "5", "300,000", "2026", "10", "25", "O")],  # 해제 거래
    ("11680", "202611"): [("래미안대치팰리스", "대치동", "84.97", "15", "352,000", "2026", "11", "2", ""),
                          ("은마", "대치동", "84.43", "10", "252,000", "2026", "11", "9", "")],
    ("11650", "202610"): [("반포자이", "반포동", "84.94", "20", "395,000", "2026", "10", "7", ""),
                          ("반포자이", "반포동", "84.94", "9", "380,000", "2026", "10", "18", ""),
                          ("래미안원베일리", "반포동", "84.95", "25", "610,000", "2026", "10", "22", "")],
}
MOLIT_KEY = "test-only-service-key"


def _molit_xml(code: str, ym: str) -> str:
    items = "".join(
        f"<item><sggCd>{code}</sggCd><umdNm>{u}</umdNm><aptNm>{a}</aptNm><excluUseAr>{ar}</excluUseAr>"
        f"<dealYear>{y}</dealYear><dealMonth>{mo}</dealMonth><dealDay>{d}</dealDay><dealAmount>{amt}</dealAmount>"
        f"<floor>{fl}</floor><buildYear>1979</buildYear><cdealType>{c}</cdealType><dealingGbn>중개거래</dealingGbn></item>"
        for a, u, ar, fl, amt, y, mo, d, c in MOLIT.get((code, ym), []))
    n = len(MOLIT.get((code, ym), []))
    return (f'<?xml version="1.0" encoding="UTF-8"?><response><header><resultCode>000</resultCode>'
            f"<resultMsg>OK</resultMsg></header><body><items>{items}</items><numOfRows>1000</numOfRows>"
            f"<pageNo>1</pageNo><totalCount>{n}</totalCount></body></response>")


def _items(start: int, n: int) -> str:
    return "".join(
        f'<li class="news_item"><a class="title" href="/article/{i}">{TITLES[i % len(TITLES)]} #{i}</a>'
        f'<span class="press">테스트일보</span></li>' for i in range(start, start + n))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 조용히
        pass

    def do_GET(self):
        p = urlparse(self.path)
        if p.path == "/robots.txt":
            body, code = "User-agent: *\nDisallow: /private\n", 200
        elif p.path == "/news":  # url_param 페이지네이션 (정적)
            page = int(parse_qs(p.query).get("page", ["1"])[0])
            body, code = f"<html><body><ul class='news_list'>{_items((page - 1) * 40, 40)}</ul></body></html>", 200
        elif p.path == "/news-more":  # '더보기' 버튼 동적 로딩 (영상의 네이버 스포츠 시나리오)
            body = f"""<html><body><ul class="news_list" id="list">{_items(0, 40)}</ul>
<button class="btn_more" onclick="more()">더보기</button>
<script>
const T={TITLES!r}; let loaded=40;
function more(){{ const ul=document.getElementById('list'); let h='';
  for(let i=loaded;i<loaded+40;i++){{ h+=`<li class="news_item"><a class="title" href="/article/${{i}}">${{T[i%T.length]}} #${{i}}</a><span class="press">테스트일보</span></li>`; }}
  ul.insertAdjacentHTML('beforeend', h); loaded+=40; }}
</script></body></html>"""
            code = 200
        elif p.path == "/realestate":  # 부동산 주제 탐지용
            items = "".join(f'<li class="news_item"><a class="title" href="/re/{i}">{t} #{i}</a></li>'
                            for i, t in enumerate(RE_TITLES))
            body, code = f"<html><body><ul>{items}</ul></body></html>", 200
        elif p.path == "/re-news":
            items = "".join(f'<li class="news_item"><a class="title" href="/re-news/{i}">{t}</a><p class="desc">{d}</p></li>'
                            for i, (t, d) in enumerate(RE_NEWS))
            body, code = f"<html><body><ul>{items}</ul></body></html>", 200
        elif p.path == "/molit-api":
            qs = {k: v[0] for k, v in parse_qs(p.query).items()}
            if qs.get("serviceKey") != MOLIT_KEY:
                body = ("<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>"
                        "<returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"
                        "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")
            else:
                body = _molit_xml(qs.get("LAWD_CD", ""), qs.get("DEAL_YMD", ""))
            code = 200
        elif p.path == "/xss":  # javascript: 링크·수식 주입 제목
            body = ('<ul><li class="news_item"><a class="title" href="javascript:alert(1)">악성 링크 기사 제목</a></li>'
                    '<li class="news_item"><a class="title" href="/ok/1">=HYPERLINK("http://evil","클릭")</a></li></ul>')
            code = 200
        elif p.path == "/redirect-internal":  # 외부→내부망 리다이렉트(SSRF 우회 시도)
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/internal-admin")
            self.end_headers()
            return
        elif p.path.startswith("/private"):
            body, code = "secret", 200
        else:
            body, code = "not found", 404
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="session")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
async def anon_client():
    """로그인하지 않은 클라이언트."""
    import httpx

    from app.db import init_db
    from app.infra.bus import TOPIC_CRAWL_REQUESTED, get_bus
    from app.main import app
    from app.seed import seed
    from app.services.jobs import handle_crawl_requested

    await init_db()
    await seed()
    bus = get_bus()
    if not bus._handlers.get(TOPIC_CRAWL_REQUESTED):
        from app.infra.bus import TOPIC_IMPROVE_REQUESTED
        from app.rag.improve_graph import handle_improve_requested

        bus.subscribe(TOPIC_CRAWL_REQUESTED, handle_crawl_requested)
        bus.subscribe(TOPIC_IMPROVE_REQUESTED, handle_improve_requested)
        from app.infra.bus import TOPIC_OFFICIAL_SYNC
        from app.official.service import handle_sync_requested

        bus.subscribe(TOPIC_OFFICIAL_SYNC, handle_sync_requested)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def app_client(anon_client):
    """관리자로 로그인(본인 확인)된 클라이언트."""
    r = await anon_client.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 200, r.text
    yield anon_client


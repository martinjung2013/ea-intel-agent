"""robots.txt 해석 (RFC 9309 최장 일치 + Python 해석기의 보수적 결합, DEC-42 런타임 결함).

국토교통부 robots.txt는 `Allow: /`가 `Disallow: /search/`보다 먼저 나온다. Python `RobotFileParser`는 먼저 나온 규칙을
적용해 `/search/`를 허용했다. RFC 9309는 가장 긴 일치 규칙을 적용하므로 거부가 맞다.
판정은 두 해석이 모두 허용할 때만 허용한다(어느 쪽이든 거부면 거부).
"""
from app.crawler.policy import robots_allows

UA = "EA-Intel-Agent/1.0 (+contact: ea-intel-admin)"
MOLIT = "User-agent: *\nAllow: /\nDisallow : /search/\nDisallow : /USR/BORD0201/m_17/BRD.jsp\n"


def test_longest_match_disallow_wins_over_earlier_allow():
    assert robots_allows(MOLIT, UA, "https://www.molit.go.kr/USR/NEWS/m_71/lst.jsp")
    assert not robots_allows(MOLIT, UA, "https://www.molit.go.kr/search/x")
    assert not robots_allows(MOLIT, UA, "https://www.molit.go.kr/USR/BORD0201/m_17/BRD.jsp?id=1")


def test_disallow_all_first_stays_denied_conservatively():
    seoul = "User-agent: *\nDisallow: /\nAllow: /main\n"
    assert not robots_allows(seoul, UA, "https://www.seoul.go.kr/main/index.jsp")  # Python 해석기 거부 → 거부 유지


def test_specific_agent_group_and_wildcards():
    txt = "User-agent: *\nDisallow: /\n\nUser-agent: EA-Intel-Agent\nAllow: /news/\nDisallow: /*.pdf$\n"
    assert robots_allows(txt, UA, "https://a.go.kr/news/1")
    assert not robots_allows(txt, UA, "https://a.go.kr/news/a.pdf")
    # 전용 그룹이 있으면 `*` 그룹은 쓰지 않는다(RFC 9309 2.2.1) — 전용 그룹 규칙에 걸리지 않는 경로는 허용
    assert robots_allows(txt, UA, "https://a.go.kr/other")
    only_star = "User-agent: *\nDisallow: /\n"
    assert not robots_allows(only_star, UA, "https://a.go.kr/other")


def test_empty_or_missing_robots_allows():
    assert robots_allows("", UA, "https://quotes.toscrape.com/")


# ---------- robots.txt 가져오기 (RFC 9309 2.3: 리다이렉트 최대 5회, 4xx = 제한 없음, 5xx·접속 불가 = 전체 거부) ----------
import httpx  # noqa: E402
import pytest  # noqa: E402

from app.crawler.policy import DENY_ALL, fetch_robots  # noqa: E402


@pytest.fixture
def allow_hosts(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "crawler_allowed_domains", "www.molit.go.kr,www.moef.go.kr,mofe.go.kr")
    monkeypatch.setattr(get_settings(), "crawler_block_private_ips", False)


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_fetch_follows_cookie_self_redirect(allow_hosts):
    def h(req):  # 국토교통부형: 첫 요청에 쿠키를 주며 같은 주소로 307
        if "visited=1" in req.headers.get("cookie", ""):
            return httpx.Response(200, text="User-agent: *\nDisallow: /search/\n")
        return httpx.Response(307, headers={"location": str(req.url), "set-cookie": "visited=1; Path=/"})
    async with _client(h) as c:
        assert "Disallow: /search/" in await fetch_robots("https://www.molit.go.kr", c)


async def test_fetch_follows_cross_host_redirect_only_to_allowed(allow_hosts):
    def h(req):
        if req.url.host == "www.moef.go.kr":
            return httpx.Response(301, headers={"location": "https://mofe.go.kr/robots.txt"})
        return httpx.Response(200, text="User-agent: *\nDisallow: /sch/\n")
    async with _client(h) as c:
        assert "Disallow: /sch/" in await fetch_robots("https://www.moef.go.kr", c)

    def evil(req):
        return httpx.Response(302, headers={"location": "https://elsewhere.example.com/robots.txt"})
    async with _client(evil) as c:
        assert await fetch_robots("https://www.moef.go.kr", c) == DENY_ALL


@pytest.mark.parametrize("status,expected", [(404, ""), (403, ""), (500, DENY_ALL), (503, DENY_ALL)])
async def test_fetch_status_semantics(allow_hosts, status, expected):
    async with _client(lambda req: httpx.Response(status, text="x")) as c:
        assert await fetch_robots("https://www.molit.go.kr", c) == expected


async def test_fetch_unreachable_or_redirect_loop_denies(allow_hosts):
    def boom(req):
        raise httpx.ConnectTimeout("timeout", request=req)
    async with _client(boom) as c:
        assert await fetch_robots("https://www.molit.go.kr", c) == DENY_ALL
    async with _client(lambda req: httpx.Response(307, headers={"location": str(req.url)})) as c:
        assert await fetch_robots("https://www.molit.go.kr", c) == DENY_ALL  # 쿠키 없이 무한 307 → 5회 초과

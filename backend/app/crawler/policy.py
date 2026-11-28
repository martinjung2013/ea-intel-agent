"""수집 정책: robots.txt 준수, 허용 도메인, 도메인별 요청 간격(레이트리밋)."""
import asyncio
import ipaddress
import re
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings
from app.infra.cache import get_cache


class CrawlPolicyError(Exception):
    pass


_robots_cache: dict[str, str] = {}  # 사이트 루트 → robots.txt 본문(없거나 오류면 "")


def _rfc9309_allows(text: str, user_agent: str, url: str) -> bool:
    """RFC 9309 해석: 우리 UA 제품 토큰 그룹(없으면 `*`)에서 가장 길게 일치하는 규칙을 적용, 길이가 같으면 허용."""
    token = user_agent.split("/", 1)[0].strip().lower()
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if rules:  # 규칙 뒤에 오는 user-agent는 새 그룹의 시작
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif key in ("allow", "disallow") and agents:
            rules.append((key, value))
    if agents:
        groups.append((agents, rules))
    specific = [r for a, r in groups if any(x != "*" and x in token for x in a)]
    chosen = [rule for r in (specific or [r for a, r in groups if "*" in a]) for rule in r]
    parsed = urlparse(url)
    target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    best: tuple[int, bool] = (-1, True)  # (일치 길이, 허용 여부)
    for kind, pattern in chosen:
        if not pattern:
            continue  # 빈 Disallow = 제한 없음
        regex = re.escape(pattern).replace(r"\*", ".*")
        if regex.endswith(r"\$"):
            regex = regex[:-2] + "$"
        if re.match(regex, target):
            allow = kind == "allow"
            if len(pattern) > best[0] or (len(pattern) == best[0] and allow):
                best = (len(pattern), allow)
    return best[1]


def robots_allows(text: str, user_agent: str, url: str) -> bool:
    """두 해석(Python `RobotFileParser`의 선순위 규칙, RFC 9309 최장 일치)이 모두 허용할 때만 허용한다(보수적)."""
    rp = RobotFileParser()
    rp.parse(text.splitlines())
    return rp.can_fetch(user_agent, url) and _rfc9309_allows(text, user_agent, url)


async def _resolves_to_private(host: str) -> bool:
    """SSRF 방어: 호스트가 사설/루프백/링크로컬/예약 대역으로 해석되면 True."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return False  # 해석 실패는 이후 요청 단계에서 오류 처리
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return True
    return False


_private_cache: dict[str, bool] = {}


async def check_target(url: str) -> None:
    """모든 요청(리다이렉트·브라우저 하위 요청 포함)에 적용: 스킴, 허용 도메인, 내부망 차단."""
    s = get_settings()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise CrawlPolicyError(f"지원하지 않는 스킴입니다: {parsed.scheme}")
    host = (parsed.hostname or "").lower()
    if not s.allowed_domains:  # 허용목록이 비면 수집 거부(fail-closed, DEC-42 결정 2)
        raise CrawlPolicyError("허용 도메인(CRAWLER_ALLOWED_DOMAINS)이 설정되지 않아 수집할 수 없습니다")
    if not any(host == d or host.endswith("." + d) for d in s.allowed_domains):
        raise CrawlPolicyError(f"허용되지 않은 도메인입니다: {host}")
    if s.crawler_block_private_ips:
        if host not in _private_cache:
            _private_cache[host] = await _resolves_to_private(host)
        if _private_cache[host]:
            raise CrawlPolicyError(f"내부망/사설 IP 대상은 수집할 수 없습니다: {host}")


DENY_ALL = "User-agent: *\nDisallow: /\n"
ROBOTS_MAX_REDIRECTS = 5


async def fetch_robots(root: str, client: httpx.AsyncClient) -> str:
    """robots.txt 본문을 가져온다(RFC 9309 2.3).

    - 리다이렉트는 최대 5회까지 따라가고(쿠키 유지), 각 단계 대상도 `check_target`(허용목록·내부망 차단)을 통과해야 한다
    - 200 → 본문, 4xx → ""(제한 없음), 5xx·접속 불가·리다이렉트 초과·허용 밖 대상 → 전체 거부
    """
    url = root + "/robots.txt"
    for _ in range(ROBOTS_MAX_REDIRECTS + 1):
        try:
            await check_target(url)
            r = await client.get(url, follow_redirects=False)
        except (CrawlPolicyError, httpx.HTTPError):
            return DENY_ALL
        if r.is_redirect and r.headers.get("location"):
            url = str(r.url.join(r.headers["location"]))
            continue
        if r.status_code == 200:
            return r.text
        return "" if 400 <= r.status_code < 500 else DENY_ALL
    return DENY_ALL


async def check_allowed(url: str) -> None:
    """페이지 진입 시: check_target + robots.txt."""
    s = get_settings()
    await check_target(url)
    if not s.crawler_respect_robots:
        return
    root = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    text = _robots_cache.get(root)
    if text is None:
        async with httpx.AsyncClient(timeout=10, headers={"User-Agent": s.crawler_user_agent}) as c:
            text = await fetch_robots(root, c)
        if text != DENY_ALL:  # 일시 장애로 인한 전체 거부는 캐시하지 않고 다음 요청 때 다시 받는다
            _robots_cache[root] = text
    if not robots_allows(text, s.crawler_user_agent, url):
        raise CrawlPolicyError(f"robots.txt 정책상 수집이 금지된 경로입니다: {url}")


async def throttle(url: str) -> None:
    """도메인별 최소 간격 보장. Redis가 있으면 분산 워커 간에도 공유된다."""
    s = get_settings()
    host = urlparse(url).netloc
    cache = get_cache()
    key = f"ratelimit:{host}"
    while True:
        last = await cache.get(key)
        now = time.time()
        if last is None or now - float(last) >= s.crawler_min_interval_sec:
            await cache.set(key, str(now), ttl=int(s.crawler_min_interval_sec) + 5)
            return
        await asyncio.sleep(s.crawler_min_interval_sec - (now - float(last)))

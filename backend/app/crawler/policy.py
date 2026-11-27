"""수집 정책: robots.txt 준수, 허용 도메인, 도메인별 요청 간격(레이트리밋)."""
import asyncio
import ipaddress
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings
from app.infra.cache import get_cache


class CrawlPolicyError(Exception):
    pass


_robots_cache: dict[str, RobotFileParser] = {}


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


async def check_allowed(url: str) -> None:
    """페이지 진입 시: check_target + robots.txt."""
    s = get_settings()
    await check_target(url)
    if not s.crawler_respect_robots:
        return
    root = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    rp = _robots_cache.get(root)
    if rp is None:
        rp = RobotFileParser()
        try:
            async with httpx.AsyncClient(timeout=10, headers={"User-Agent": s.crawler_user_agent}) as c:
                r = await c.get(root + "/robots.txt")
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except httpx.HTTPError:
            rp.parse([])
        _robots_cache[root] = rp
    if not rp.can_fetch(s.crawler_user_agent, url):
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

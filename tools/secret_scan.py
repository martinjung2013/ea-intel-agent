"""(SUNMON tools/secret_scan.py 사본, DEC-43 ea-intel pre-commit용)

흐름: 대상 파일(인자 또는 스테이징 목록) → 줄마다 비밀 패턴·IP 리터럴 탐지 → 값은 앞 4자만 남겨 가림 → 발견 1건 이상이면 종료 코드
1

Scan staged (or given) files for secrets and real IP literals before commit (T-001, C-SEC-13).

Usage:
    python tools/secret_scan.py            # scan files staged in git
    python tools/secret_scan.py FILE ...   # scan the given files

Findings are printed with the value masked (first 4 characters + ****). Exit code 1 when anything is found.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PATTERNS: dict[str, re.Pattern[str]] = {
    "aws-access-key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "github-token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    "slack-token": re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}"),
    "anthropic-or-openai-key": re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}"),
    "private-key": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"),
    "telegram-bot-token": re.compile(r"\b[0-9]{8,10}:[A-Za-z0-9_-]{35}\b"),
    "assigned-secret": re.compile(
        r"(?i)\b(?:password|passwd|secret|token|api_key|apikey)\b\s*[:=]\s*[\"']([^\"'\s]{8,})[\"']"
    ),
}
IPV4 = re.compile(r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b")
ALLOWED_IPS = {"169.254.169.254"}  # metadata address, documented as blocked (ADR-015)
DOC_NETWORKS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".xlsx", ".tgz", ".zip", ".pdf", ".lock"}


@dataclass(frozen=True)
class Finding:
    kind: str
    line: int
    preview: str


def _mask(value: str) -> str:
    """값을 앞 4자 + **** 로 가린다(출력에 원문을 남기지 않는다)."""
    return value[:4] + "****"


def _ip_allowed(text: str) -> bool:
    """문서용·루프백·메타데이터 등 허용 대역 IP인지 본다."""
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return True  # not an IP (e.g. version string 1.2.3.400)
    if addr.is_unspecified or addr.is_loopback:  # 0.0.0.0 listeners/CIDRs, 127.0.0.1 bindings
        return True
    return text in ALLOWED_IPS or any(addr in net for net in DOC_NETWORKS)


def find_secrets(text: str) -> list[Finding]:
    """본문에서 비밀 패턴과 허용되지 않은 IP 리터럴을 찾는다."""
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in PATTERNS.items():
            for match in pattern.finditer(line):
                value = match.group(1) if match.groups() else match.group(0)
                findings.append(Finding(kind, number, _mask(value)))
        for match in IPV4.finditer(line):
            if not _ip_allowed(match.group(0)):
                findings.append(Finding("ip-literal", number, _mask(match.group(0))))
    return findings


def _staged_files() -> list[Path]:
    """git 스테이징된(추가·수정) 파일 목록."""
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return [Path(p) for p in out.stdout.splitlines() if p]


def main(argv: list[str]) -> int:
    """인자 파일 또는 스테이징 파일을 검사하고 발견 건수로 종료 코드를 정한다."""
    files = [Path(a) for a in argv] if argv else _staged_files()
    total = 0
    for path in files:
        if path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        for f in find_secrets(path.read_text(encoding="utf-8", errors="replace")):
            print(f"{path}:{f.line}: {f.kind}: {f.preview}")
            total += 1
    if total:
        print(f"secret_scan: {total} finding(s). Remove the value, rotate it if it was real, then retry.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

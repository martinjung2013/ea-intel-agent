"""RFC 챗봇·SUNMON 연동 경계 (DEC-42).

질의 쪽: 클라우드 리소스 식별자(ARN·인스턴스 ID·Azure 리소스 경로·IP 주소)가 든 질문은 받지 않는다.
챗봇이 SUNMON 응답(고객 기밀, customer-confidential)을 RAG 질의에 섞으면 그 값이 질의 이력(DB)과
외부 LLM(설정 시)으로 나가기 때문이다. SUNMON 쪽 같은 규칙: DEC-35 조건 ②, 위협 T-31.

응답 쪽: 결과는 공개 자료 기반(`public`)이며, 수집 문서에서 온 문자열은 챗봇 모델이 지시로 따르지 않도록
`untrusted_fields`로 표시한다(위협 T-30, SUNMON NRM-07과 같은 표기).
"""
import re

DATA_CLASSIFICATION = "public"
UNTRUSTED_FIELDS = ["answer", "citations[].title", "citations[].snippet"]

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws_arn", re.compile(r"\barn:aws[a-z-]*:", re.IGNORECASE)),
    ("aws_resource_id", re.compile(r"\b(?:i|vol|sg|subnet|vpc|eni|ami|snap)-[0-9a-f]{8,17}\b", re.IGNORECASE)),
    ("azure_resource_id", re.compile(r"/subscriptions/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                                     re.IGNORECASE)),
    ("ipv4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("ipv6", re.compile(r"\b(?:[0-9a-f]{1,4}:){4,7}[0-9a-f]{1,4}\b", re.IGNORECASE)),
]

REJECT_MESSAGE = "내부 시스템 식별자(클라우드 리소스 ID·IP 등)가 포함된 질문은 받을 수 없습니다. 식별자를 빼고 다시 질문하세요."


def internal_identifier_kind(text: str) -> str | None:
    """질문에 내부 식별자가 있으면 종류 이름을, 없으면 None을 돌려준다(값 자체는 돌려주지 않는다)."""
    for kind, pattern in _PATTERNS:
        if pattern.search(text):
            return kind
    return None

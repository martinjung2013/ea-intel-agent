"""LangChain ChatAnthropic 팩토리.

- 기본 모델: claude-opus-5-5 (adaptive thinking 기본 동작, effort로 비용/품질 조절)
- 구조화 출력은 method="json_schema"(output_config.format) 사용
  ※ Opus 5.5는 강제 tool_choice를 지원하지 않으므로 function_calling 방식 대신 json_schema를 쓴다.
- 서버측 폴백: 안전 분류기가 거절(refusal)할 때 서버가 대체 모델로 재시도(LLM_SERVER_FALLBACK)
- ANTHROPIC_API_KEY가 없으면 None을 반환하고, 호출부는 규칙 기반 폴백을 사용한다.
"""
import logging
from typing import TypeVar

from pydantic import BaseModel

from app.config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_llm = None


def get_llm():
    global _llm
    s = get_settings()
    if not s.llm_enabled:
        return None
    if _llm is None:
        from langchain_anthropic import ChatAnthropic

        extra: dict = {}
        if s.llm_server_fallback:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "model_kwargs": {"fallbacks": "default"}}
        _llm = ChatAnthropic(
            model=s.llm_model,
            api_key=s.anthropic_api_key,
            max_tokens=16000,
            reasoning_effort=s.llm_effort,
            max_retries=2,
            **extra,
        )
    return _llm


async def structured(schema: type[T], system: str, user: str) -> T | None:
    """구조화 출력 호출. 실패 시 None (호출부가 폴백 처리)."""
    llm = get_llm()
    if llm is None:
        return None
    try:
        runnable = llm.with_structured_output(schema, method="json_schema")
        return await runnable.ainvoke([("system", system), ("human", user)])
    except Exception:  # 네트워크/거절/스키마 오류 → 폴백
        log.exception("LLM structured call failed; falling back to rules")
        return None

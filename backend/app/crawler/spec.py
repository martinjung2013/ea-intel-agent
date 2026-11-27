"""크롤링 명세(CrawlSpec).

영상에서 시연한 '요청서' 구조를 그대로 모델링한다.
  - 대상 URL
  - 수집 필드별 CSS 선택자(예: 기사 제목, 원문 링크)와 추출 속성(text/href)
  - '더보기' 버튼 선택자와 수집할 페이지 수
  - 헤드리스 모드 여부, CSV 출력, 타임스탬프 포함 여부
"""
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator

UseCase = Literal["POLICY", "GEO_RISK", "STAKEHOLDER", "MEDIA"]
# 주제(Topic): Use Case(활용 목적)와 직교하는 산업/도메인 분류. 4대 Use Case 카드(원본 UI)는 그대로 두고 주제로 확장한다.
Topic = Literal["GENERAL", "REAL_ESTATE"]
TOPIC_LABELS: dict[str, str] = {"GENERAL": "일반", "REAL_ESTATE": "부동산"}
USE_CASE_LABELS: dict[str, str] = {
    "POLICY": "실시간 정책 및 규제 모니터링",
    "GEO_RISK": "글로벌 지정학적 & 거시경제 리스크 감지",
    "STAKEHOLDER": "이해관계자 맵핑 및 성향 분석",
    "MEDIA": "미디어 톤앤매너 및 여론 동향 분석",
}


class FieldSpec(BaseModel):
    name: str = Field(..., description="출력 컬럼명 (예: title, link)")
    selector: str = Field(..., description="CSS 선택자")
    attr: str = Field("text", description="text | html | href | src | 임의 속성명")
    prefix: str = Field("", description="상대 경로일 때 앞에 붙일 문자열(미지정 시 URL 기준 절대경로화)")
    required: bool = True


class PaginationSpec(BaseModel):
    mode: Literal["none", "more_button", "next_link", "url_param"] = "none"
    more_button_selector: str | None = None
    next_link_selector: str | None = None
    url_param: str | None = Field(None, description="url_param 모드에서 페이지 번호 쿼리키 (예: page)")
    max_pages: int = Field(1, ge=1, le=100)
    wait_ms: int = Field(1200, ge=0, le=15000, description="페이지 전환 후 대기")


class CrawlSpec(BaseModel):
    url: HttpUrl
    use_case: UseCase = "MEDIA"
    topic: Topic = "GENERAL"
    render: Literal["static", "browser"] = "browser"
    item_selector: str | None = Field(None, description="항목 컨테이너 선택자. 지정 시 필드 선택자는 컨테이너 기준 상대 선택자")
    fields: list[FieldSpec] = Field(..., min_length=1)
    pagination: PaginationSpec = PaginationSpec()
    headless: bool = True
    include_timestamp: bool = True
    output_format: Literal["csv", "json"] = "csv"
    dedup_key: str | None = Field(None, description="중복 판단 필드명. 기본은 link/url 필드, 없으면 첫 필드")

    @field_validator("fields")
    @classmethod
    def _unique_names(cls, v: list[FieldSpec]) -> list[FieldSpec]:
        names = [f.name for f in v]
        if len(names) != len(set(names)):
            raise ValueError("필드명이 중복되었습니다")
        return v

    def resolved_dedup_key(self) -> str:
        if self.dedup_key:
            return self.dedup_key
        for cand in ("link", "url", "href", "원문링크"):
            if any(f.name == cand for f in self.fields):
                return cand
        return self.fields[0].name

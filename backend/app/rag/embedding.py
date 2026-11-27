"""임베딩 공급자.

- hashing(기본): 문자 2·3-gram 부호 해싱 → L2 정규화. 외부 전송·비용 없음, 결정적. 의미 유사도는 제한적이므로
  운영 정확도 목표 달성을 위해 voyage 등 의미 임베딩 전환을 권장(평가셋으로 비교 후 개선 루프에서 채택).
- voyage: Voyage AI 임베딩 REST API(VOYAGE_API_KEY). 수집 문서(공개 정보)만 전송한다.
임베딩 공급자·차원을 바꾸면 전체 재색인(/api/rag/reindex)이 필요하다.
"""
import hashlib
import math
import re

import httpx

from app.config import get_settings


class HashingEmbedder:
    name = "hashing"

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        t = re.sub(r"\s+", " ", text.lower()).strip()
        grams = [t[i:i + n] for n in (2, 3) for i in range(max(len(t) - n + 1, 0))]
        grams += t.split()  # 어절 단위도 반영
        for g in grams:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


class VoyageEmbedder:
    name = "voyage"

    def __init__(self, api_key: str, model: str, dim: int) -> None:
        self.api_key, self.model, self.dim = api_key, model, dim

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        async with httpx.AsyncClient(timeout=60) as c:
            for i in range(0, len(texts), 64):
                r = await c.post("https://api.voyageai.com/v1/embeddings",
                                 headers={"Authorization": f"Bearer {self.api_key}"},
                                 json={"input": texts[i:i + 64], "model": self.model,
                                       "output_dimension": self.dim})
                r.raise_for_status()
                out += [d["embedding"] for d in r.json()["data"]]
        return out


def get_embedder():
    s = get_settings()
    if s.embed_provider == "voyage" and s.voyage_api_key:
        return VoyageEmbedder(s.voyage_api_key, s.voyage_model, s.embed_dim)
    return HashingEmbedder(s.embed_dim)


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))

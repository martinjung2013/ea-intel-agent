"""문서 → 청크. 문장 경계 우선 분할 + 겹침(overlap). 청크마다 제목을 머리말로 붙여 문맥 손실을 줄인다."""
import re


def doc_text(title: str, fields: dict, summary: str | None) -> str:
    extra = [str(v) for k, v in (fields or {}).items()
             if k not in ("title", "link", "url", "href") and v and not str(v).startswith("http")]
    parts = [title] + extra + ([summary] if summary and summary != title else [])
    return "\n".join(p.strip() for p in parts if p and p.strip())


def split(text: str, size: int, overlap: int) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?。…])\s+|\n+", text) if s.strip()]
    chunks: list[str] = []
    cur = ""
    for s in sentences:
        if cur and len(cur) + len(s) + 1 > size:
            chunks.append(cur)
            cur = cur[-overlap:] + " " + s if overlap else s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        chunks.append(cur)
    # 매우 긴 단일 문장 강제 분할
    out: list[str] = []
    for c in chunks:
        while len(c) > size * 2:
            out.append(c[:size])
            c = c[size - overlap:]
        out.append(c)
    return out or [text[:size]]


def make_chunks(title: str, fields: dict, summary: str | None, size: int, overlap: int) -> list[str]:
    body = doc_text(title, fields, summary)
    parts = split(body, size, overlap)
    return [p if p.startswith(title[:20]) else f"[{title[:60]}] {p}" for p in parts]

"""재귀 개선 그래프(LangGraph) — 시스템 단위의 재귀 개선.

  prepare → baseline → propose → evaluate → decide ─┬─(개선폭 ≥ ε, 반복 < N)→ propose …(재귀)
                                                     └─(수렴/한도)→ diagnose → finish

- 평가셋이 없거나 적으면 먼저 데이터 생성(평가셋 자동 생성)
- 탐색: 현재 최적 설정 주변을 좌표별로 섭동, 반복마다 보폭을 절반으로(수렴 보장)
- 가드레일: 근거 검증 통과율(grounded_rate)·hit@k가 기준보다 떨어지는 후보는 채택하지 않음
- 산출: 개선 시 CANDIDATE 설정 저장(운영 반영은 관리자 승인), 데이터 측 권고(격리 문서 검토·재수집·동의어·임베딩 전환)
"""
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Document, EvalItem, ImprovementRun, RagChunk
from app.rag.config_service import DEFAULT_PARAMS, SEARCH_SPACE, get_active, save_candidate
from app.rag.evaluation import PRIMARY, evaluate, generate_items, load_pool


class ImproveState(TypedDict, total=False):
    run_id: str
    requested_by: str
    base_params: dict
    base_config_id: str
    baseline: dict
    best_params: dict
    best: dict
    candidates: list[dict]
    iteration: int
    history: list[dict]
    pool: Any
    items: Any
    recommendations: list[str]
    candidate_config_id: str | None


async def prepare(state: ImproveState) -> ImproveState:
    async with SessionLocal() as db:
        n = await db.scalar(select(func.count()).select_from(EvalItem).where(EvalItem.active.is_(True)))
    if (n or 0) < 10:
        await generate_items(30)  # 데이터 생성: 평가셋 보강
    async with SessionLocal() as db:
        items = list((await db.scalars(select(EvalItem).where(EvalItem.active.is_(True)))).all())
    cfg = await get_active()
    base = {**cfg.params, "_now": datetime.now(UTC).isoformat()}  # 실행 내 모든 평가의 기준 시각 고정
    return {"base_params": base, "base_config_id": cfg.id, "items": items, "pool": await load_pool(),
            "iteration": 0, "history": []}


async def baseline(state: ImproveState) -> ImproveState:
    m = await evaluate(state["base_params"], state["items"], state["pool"], detail=True)
    return {"baseline": m, "best": m, "best_params": dict(state["base_params"])}


def _perturb(params: dict, iteration: int) -> list[dict]:
    out = []
    shrink = 2 ** iteration
    for key, (lo, hi, step) in SEARCH_SPACE.items():
        cur = params.get(key, DEFAULT_PARAMS[key])
        st = step / shrink
        for delta in (-st, st):
            v = min(hi, max(lo, cur + delta))
            v = round(v, 3) if isinstance(step, float) else int(round(v))
            if v != cur:
                out.append({**params, key: v})
    out.append({**params, "query_expansion": not params.get("query_expansion", True)})
    return out


async def propose(state: ImproveState) -> ImproveState:
    return {"candidates": _perturb(state["best_params"], state["iteration"])}


def _ok_guardrail(m: dict, ref: dict) -> bool:
    return (m["grounded_rate"] >= ref["grounded_rate"] - 0.02 and m["hit_at_k"] >= ref["hit_at_k"] - 0.02
            and m.get("abstain_acc", 1) >= ref.get("abstain_acc", 1) - 0.02)  # 환각(오답 보류 실패) 증가 금지


async def evaluate_candidates(state: ImproveState) -> ImproveState:
    best_p, best_m = state["best_params"], state["best"]
    tried = []
    for p in state["candidates"]:
        m = await evaluate(p, state["items"], state["pool"])
        tried.append({"params": p, "metrics": m})
        if m[PRIMARY] > best_m[PRIMARY] and _ok_guardrail(m, state["baseline"]):
            best_p, best_m = p, m
    gain = round(best_m[PRIMARY] - state["best"][PRIMARY], 4)
    rec = {"iteration": state["iteration"] + 1, "tried": len(tried), "gain": gain,
           "best_metrics": {k: v for k, v in best_m.items() if k != "failures"}, "best_params": best_p}
    return {"history": state["history"] + [rec], "iteration": state["iteration"] + 1,
            "best_params": best_p if gain > 0 else state["best_params"],
            "best": best_m if gain > 0 else state["best"]}


# 데이터 재귀 루프 상한(개선 실행 1건당 최대 반복). 설정값이 더 커도 이 값으로 잘라낸다 — CLAUDE.md 규칙
DATA_LOOP_MAX = 6


def max_iterations() -> int:
    return max(1, min(get_settings().improve_max_iterations, DATA_LOOP_MAX))


def decide(state: ImproveState) -> str:
    s = get_settings()
    last = state["history"][-1]
    if last["gain"] < s.improve_min_gain or state["iteration"] >= max_iterations():
        return "diagnose"  # 수렴(개선폭 < ε) 또는 반복 한도
    return "propose"


async def diagnose(state: ImproveState) -> ImproveState:
    """실패 사례 → 데이터 측 원인 분류 및 권고(사람이 실행)."""
    s = get_settings()
    fails = state["baseline"].get("failures", [])
    recs: list[str] = []
    async with SessionLocal() as db:
        quarantined = await db.scalar(select(func.count()).select_from(Document).where(Document.dq_status == "QUARANTINED"))
        stale = await db.scalar(select(func.count()).select_from(RagChunk).where(
            RagChunk.collected_at < datetime.now(UTC) - timedelta(days=30)))
    miss = [f for f in fails if not f["rank"]]
    if miss:
        k = state["best_params"].get("top_k", 5)
        recs.append(f"검색 실패 {len(miss)}건: 정답 문서가 상위 {k}건 밖 — 동의어 사전 보강 또는 의미 임베딩 검토")
    if quarantined:
        recs.append(f"품질 격리 문서 {quarantined}건 검토(오탐이면 RELEASED로 해제 후 재평가)")
    if stale:
        recs.append(f"30일 경과 청크 {stale}건 — 해당 소스 재수집(정기 수집 cron 단축) 권장")
    if s.embed_provider == "hashing":
        recs.append("임베딩이 해싱 방식(어휘 기반) — voyage 등 의미 임베딩으로 전환 후 평가셋으로 비교 권장")
    num_fail = [f for f in fails if f["kind"] == "numeric" and not f["answer_ok"]]
    if num_fail:
        recs.append(f"수치 질의 오답 {len(num_fail)}건 — 청크 분할 시 수치 문장 보존(chunk_size 확대) 검토")
    return {"recommendations": recs}


async def finish(state: ImproveState) -> ImproveState:
    base, best = state["baseline"], state["best"]
    cand_id = None
    if best[PRIMARY] > base[PRIMARY]:
        params = {k: v for k, v in state["best_params"].items() if not k.startswith("_")}
        metrics = {k: v for k, v in best.items() if k != "failures"}
        cfg = await save_candidate(params, metrics, created_by=f"improve:{state['run_id']}")
        cand_id = cfg.id
    async with SessionLocal() as db:
        run = await db.get(ImprovementRun, state["run_id"])
        run.status = "DONE"
        run.base_config_id = state["base_config_id"]
        run.best_config_id = cand_id
        run.iterations = state["history"]
        run.recommendations = state.get("recommendations", [])
        run.baseline = {k: v for k, v in base.items() if k != "failures"}
        run.best = {k: v for k, v in best.items() if k != "failures"}
        run.finished_at = datetime.now(UTC)
        await db.commit()
    return {"candidate_config_id": cand_id}


def build_improve_graph():
    g = StateGraph(ImproveState)
    for name, fn in [("prepare", prepare), ("baseline", baseline), ("propose", propose),
                     ("evaluate", evaluate_candidates), ("diagnose", diagnose), ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "baseline")
    g.add_edge("baseline", "propose")
    g.add_edge("propose", "evaluate")
    g.add_conditional_edges("evaluate", decide)
    g.add_edge("diagnose", "finish")
    g.add_edge("finish", END)
    return g.compile()


improve_graph = build_improve_graph()


async def run_improvement(run_id: str) -> None:
    try:
        # recursion_limit: prepare·baseline + (propose·evaluate) × DATA_LOOP_MAX + diagnose·finish + 여유
        await improve_graph.ainvoke({"run_id": run_id}, {"recursion_limit": 2 + 2 * DATA_LOOP_MAX + 4})
    except Exception as e:
        async with SessionLocal() as db:
            run = await db.get(ImprovementRun, run_id)
            if run:
                run.status, run.error, run.finished_at = "FAILED", f"{type(e).__name__}: {e}", datetime.now(UTC)
                await db.commit()
        raise


async def handle_improve_requested(payload: dict) -> None:
    await run_improvement(payload["run_id"])

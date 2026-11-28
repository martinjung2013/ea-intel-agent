"""배포 이력·Prod 승인 게이트 시험 (DEC-43).

Prod 기록은 실제 서비스 모델과의 매핑을 담는다: Azure 서비스·SKU·리소스 ID, 이미지 다이제스트·git 커밋,
AI 모델·RAG 설정 버전·허용 도메인, 검증(E2E) 결과·승인자·롤백 대상. 게이트는 같은 커밋의 STG 통과 기록과 승인이 있어야 연다.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("deploy_history", ROOT / "tools" / "deploy_history.py")
dh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dh)

COMMIT = "795cc212dfb3"
DIGEST = "sha256:" + "a" * 64


def _record(env="stg", commit=COMMIT, fail=0, strict=True, approval=None, rollback=None, profile=None):
    return {
        "schema": dh.SCHEMA, "id": f"{env}-20261128T000000Z", "env": env, "system": "ea-intel",
        "deployed_at": "2026-11-28T00:00:00Z", "deployer": "operator",
        "git": {"commit": commit, "dirty": False},
        "build": {"profile": profile or env, "comments_stripped": env == "prod"},
        "images": [{"name": n, "tag": f"{commit}-{env}", "digest": DIGEST}
                   for n in ("ea-intel-backend", "ea-intel-mcp", "ea-intel-web", "ea-intel-e2e")],
        "azure": {"resource_group": f"rg-eaintel-{env}-krc", "location": "koreacentral",
                  "resources": [{"component": "kafka", "azureService": "Azure Event Hubs(Kafka)", "sku": "Standard/1TU",
                                 "id": "/subscriptions/x/resourceGroups/rg/providers/Microsoft.EventHub/namespaces/n"}]},
        "models": {"llm_model": "claude-opus-5-5", "embed_provider": "hashing", "rag_config_version": 1,
                   "crawler_allowed_domains": ["www.korea.kr"]},
        "verification": {"e2e": {"pass": 11, "fail": fail, "na": 0, "strict": strict}},
        "approval": approval, "rollback_to": rollback,
    }


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "deploy" / "history").mkdir(parents=True)
    (tmp_path / "deploy" / "approvals").mkdir(parents=True)
    return tmp_path


def _write(repo, rec):
    p = repo / "deploy" / "history" / rec["env"] / f"{rec['id']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec), encoding="utf-8")


def test_valid_records_pass_schema():
    assert dh.validate(_record()) == []
    prod = _record("prod", approval={"approver": "approver-a", "approved_at": "2026-11-28T00:00:00Z",
                                     "promoted_from": "stg-20261128T000000Z"})
    assert dh.validate(prod) == []


@pytest.mark.parametrize("mutate,expect", [
    (lambda r: r["images"][0].update(digest="latest"), "digest"),
    (lambda r: r.update(env="qa"), "env"),
    (lambda r: r["models"].pop("rag_config_version"), "rag_config_version"),
    (lambda r: r["azure"]["resources"].clear(), "resources"),
    (lambda r: r["git"].update(dirty=True), "dirty"),
])
def test_invalid_records_are_rejected(mutate, expect):
    r = _record()
    mutate(r)
    assert any(expect in e for e in dh.validate(r))


def test_prod_record_requires_approval_and_stripped_build():
    r = _record("prod")
    assert any("approval" in e for e in dh.validate(r))
    r["approval"] = {"approver": "a", "approved_at": "2026-11-28T00:00:00Z", "promoted_from": "stg-x"}
    r["build"]["comments_stripped"] = False
    assert any("comments_stripped" in e for e in dh.validate(r))


def test_records_must_not_contain_secret_like_values():
    r = _record()
    r["models"]["note"] = "rediss://:abcdefghijklmnop@host:10000"
    assert any("비밀" in e for e in dh.validate(r))


def test_gate_requires_stg_pass_and_approval(repo):
    assert not dh.gate(repo, "prod", COMMIT).ok  # 기록 없음
    _write(repo, _record("stg", fail=1))
    assert "E2E" in dh.gate(repo, "prod", COMMIT).reason
    _write(repo, _record("stg"))
    assert "승인" in dh.gate(repo, "prod", COMMIT).reason
    dh.approve(repo, "prod", COMMIT, "approver-a", "stg-20261128T000000Z")
    g = dh.gate(repo, "prod", COMMIT)
    assert g.ok and g.promoted_from == "stg-20261128T000000Z"
    assert not dh.gate(repo, "prod", "000000000000").ok  # 다른 커밋은 승인 없음


def test_gate_rejects_non_strict_stg_e2e(repo):
    _write(repo, _record("stg", strict=False))
    dh.approve(repo, "prod", COMMIT, "approver-a", "stg-20261128T000000Z")
    assert not dh.gate(repo, "prod", COMMIT).ok


def test_non_prod_gate_is_open(repo):
    assert dh.gate(repo, "stg", COMMIT).ok and dh.gate(repo, "dev", COMMIT).ok


def test_repository_history_is_valid():
    """저장소에 커밋된 모든 배포 기록이 스키마를 지킨다(하네스: pre-commit·CI)."""
    assert dh.verify_all(ROOT) == []

"""배포 이력·Prod 승인 게이트 (DEC-43).

흐름: [배포 스크립트] 배포·E2E 완료 → record(JSON 기록, 스키마 검사) → deploy/history/<env>/<id>.json 저장
      [Prod 전] approve(승인 기록: 커밋·승인자·승격 원본 STG 기록) → gate(같은 커밋 STG 엄격 E2E 통과 + 승인 확인)
      → 열리면 Prod 배포 → record(Prod: 주석 제거 빌드·승인·롤백 대상 포함)
      [하네스] verify_all: 저장소의 모든 기록 스키마·비밀 유사 값 검사(pre-commit·시험)

  python tools/deploy_history.py approve --env prod --commit <12자리> --approver <이름> --from <STG 기록 ID>
  python tools/deploy_history.py gate --env prod --commit <12자리>
  python tools/deploy_history.py record --file <작성된 기록 JSON>
  python tools/deploy_history.py verify
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = "deploy-record/v1"  # ea-intel·SUNMON 공용
SYSTEMS = ("ea-intel", "sunmon")
ENVS = ("dev", "stg", "prod")
ROOT = Path(__file__).resolve().parents[1]
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{12,40}$")
_SECRET = re.compile(r"(rediss?://[^@\s]*:[^@\s]+@|postgres(ql)?(\+\w+)?://[^@\s]*:[^@\s]+@|SharedAccessKey=|AccountKey=|"
                     r"-----BEGIN|AKIA[0-9A-Z]{16}|sk-ant-)", re.IGNORECASE)


@dataclass
class Gate:
    """게이트 판정 결과."""

    ok: bool
    reason: str = ""
    promoted_from: str | None = None


def validate(rec: dict[str, Any]) -> list[str]:
    """기록 한 건의 오류 목록(빈 목록이면 통과)."""
    errs: list[str] = []
    if rec.get("schema") != SCHEMA:
        errs.append("schema 불일치")
    if rec.get("system") not in SYSTEMS:
        errs.append("system은 ea-intel|sunmon")
    if rec.get("env") not in ENVS:
        errs.append("env는 dev|stg|prod")
    git = rec.get("git") or {}
    if not _COMMIT.match(str(git.get("commit", ""))):
        errs.append("git.commit 형식")
    if git.get("dirty") is not False:
        errs.append("git.dirty: 커밋되지 않은 변경이 있는 상태로 배포할 수 없다")
    images = rec.get("images") or []
    if not images:
        errs.append("images 없음")
    for img in images:
        if not _DIGEST.match(str(img.get("digest", ""))):
            errs.append(f"images.digest 형식: {img.get('name')}")
    res = (rec.get("azure") or {}).get("resources") or []
    if not res:
        errs.append("azure.resources 없음(서비스·SKU·리소스 ID 매핑)")
    for r in res:
        if not all(r.get(k) for k in ("component", "azureService", "sku", "id")):
            errs.append("azure.resources 항목에 component·azureService·sku·id 필요")
    models = rec.get("models") or {}
    for k in ("llm_model", "embed_provider", "rag_config_version", "crawler_allowed_domains"):
        if k not in models:
            errs.append(f"models.{k} 없음")
    e2e = (rec.get("verification") or {}).get("e2e") or {}
    if not {"pass", "fail", "na", "strict"} <= e2e.keys():
        errs.append("verification.e2e에 pass·fail·na·strict 필요")
    if rec.get("env") == "prod":
        ap = rec.get("approval") or {}
        if not (ap.get("approver") and ap.get("approved_at") and ap.get("promoted_from")):
            errs.append("prod는 approval(approver·approved_at·promoted_from) 필수")
        if (rec.get("build") or {}).get("comments_stripped") is not True:
            errs.append("prod는 build.comments_stripped=true(주석 제거 빌드) 필수")
    if _SECRET.search(json.dumps(rec, ensure_ascii=False)):
        errs.append("비밀로 보이는 값이 들어 있다(연결 문자열·키) — 기록에는 이름·ID만 둔다")
    return errs


def _records(root: Path, env: str) -> list[dict[str, Any]]:
    """환경별 기록(ID 순)."""
    d = Path(root) / "deploy" / "history" / env
    if not d.exists():
        return []
    return [dict(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(d.glob("*.json"))]


def approve(root: Path, env: str, commit: str, approver: str, promoted_from: str) -> Path:
    """승인 기록을 쓴다(사람이 실행). 승인자·커밋·승격 원본을 남긴다."""
    p = Path(root) / "deploy" / "approvals" / f"{env}-{commit}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"env": env, "commit": commit, "approver": approver, "promoted_from": promoted_from,
            "approved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
    p.write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return p


def gate(root: Path, env: str, commit: str) -> Gate:
    """Prod 배포 가능 여부. dev·stg는 항상 열린다."""
    if env != "prod":
        return Gate(True)
    stg = [r for r in _records(root, "stg") if r.get("git", {}).get("commit") == commit and not validate(r)]
    if not stg:
        return Gate(False, f"커밋 {commit}의 STG 배포 기록이 없다")
    passed = [r for r in stg if r["verification"]["e2e"]["fail"] == 0 and r["verification"]["e2e"]["strict"] is True]
    if not passed:
        return Gate(False, "STG E2E(엄격 모드)가 통과하지 않았다")
    ap = Path(root) / "deploy" / "approvals" / f"prod-{commit}.json"
    if not ap.exists():
        return Gate(False, f"승인 기록이 없다: deploy/approvals/prod-{commit}.json")
    approval = json.loads(ap.read_text(encoding="utf-8"))
    if approval.get("promoted_from") not in {r["id"] for r in passed}:
        return Gate(False, "승인의 promoted_from이 통과한 STG 기록이 아니다")
    return Gate(True, "", approval["promoted_from"])


def record(root: Path, rec: dict[str, Any]) -> Path:
    """검사를 통과한 기록만 저장한다. Prod는 직전 Prod 기록을 롤백 대상으로 채운다."""
    if rec.get("env") == "prod" and rec.get("rollback_to") is None:
        prev = _records(root, "prod")
        rec["rollback_to"] = prev[-1]["id"] if prev else None
    errs = validate(rec)
    if errs:
        raise ValueError("; ".join(errs))
    p: Path = Path(root) / "deploy" / "history" / str(rec["env"]) / f"{rec['id']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes((json.dumps(rec, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return p


def verify_all(root: Path) -> list[str]:
    """저장소의 모든 기록 검사."""
    out = []
    for env in ENVS:
        for r in _records(root, env):
            out += [f"{env}/{r.get('id')}: {e}" for e in validate(r)]
    return out


def main(argv: list[str]) -> int:
    """명령행 진입점."""
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("approve")
    a.add_argument("--env", default="prod")
    a.add_argument("--commit", required=True)
    a.add_argument("--approver", required=True)
    a.add_argument("--from", dest="promoted_from", required=True)
    g = sub.add_parser("gate")
    g.add_argument("--env", required=True)
    g.add_argument("--commit", required=True)
    r = sub.add_parser("record")
    r.add_argument("--file", required=True)
    sub.add_parser("verify")
    args = ap.parse_args(argv)
    if args.cmd == "approve":
        print(approve(ROOT, args.env, args.commit, args.approver, args.promoted_from))
    elif args.cmd == "gate":
        res = gate(ROOT, args.env, args.commit)
        print(json.dumps(res.__dict__, ensure_ascii=False))
        return 0 if res.ok else 1
    elif args.cmd == "record":
        print(record(ROOT, dict(json.loads(Path(args.file).read_text(encoding="utf-8")))))
    else:
        errs = verify_all(ROOT)
        for e in errs:
            print(e)
        return 1 if errs else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

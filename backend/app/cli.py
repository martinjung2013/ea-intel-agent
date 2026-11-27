"""운영 CLI: 사용자 생성·비활성화·비밀번호 재설정.

비밀번호는 명령줄 인자로 받지 않는다(셸 기록·프로세스 목록 노출 방지). 대화형 입력 또는 EA_NEW_PASSWORD 환경변수.

  python -m app.cli create-user --username kim --name "김대리" --role analyst
  python -m app.cli reset-password --username kim
  python -m app.cli deactivate --username kim
"""
import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import select

from app.auth import ROLES, hash_password, validate_password_policy
from app.db import SessionLocal, init_db
from app.models import AuditLog, User


def _read_password() -> str:
    pw = os.environ.get("EA_NEW_PASSWORD") or getpass.getpass("새 비밀번호: ")
    validate_password_policy(pw)
    return pw


async def _run(a: argparse.Namespace) -> int:
    await init_db()
    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.username == a.username))
        if a.cmd == "create-user":
            if user:
                print("이미 있는 아이디입니다", file=sys.stderr)
                return 1
            user = User(username=a.username, display_name=a.name or a.username, role=a.role,
                        password_hash=hash_password(_read_password()))
            db.add(user)
            await db.flush()
        elif user is None:
            print("사용자를 찾을 수 없습니다", file=sys.stderr)
            return 1
        elif a.cmd == "reset-password":
            user.password_hash = hash_password(_read_password())
        elif a.cmd == "deactivate":
            user.active = False
        db.add(AuditLog(actor="cli", action=f"auth.{a.cmd}", target=user.id, detail={}))
        await db.commit()
    print(f"완료: {a.cmd} {a.username}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    ap.add_argument("cmd", choices=["create-user", "reset-password", "deactivate"])
    ap.add_argument("--username", required=True)
    ap.add_argument("--name")
    ap.add_argument("--role", default="analyst", choices=ROLES)
    sys.exit(asyncio.run(_run(ap.parse_args())))


if __name__ == "__main__":
    main()

"""국토교통부 「전국 법정동」 CSV → 시군구 법정동코드(LAWD_CD) 모듈 생성.

원천: 공공데이터포털 '국토교통부_전국 법정동'(데이터셋 15063424) CSV
      컬럼: 법정동코드(10자리), 시도명, 시군구명, 읍면동명, 리명, 순번, 생성일자 — 현행(존재) 코드만 수록
사용:  python scripts/gen_lawd_codes.py <원본.csv>
산출:  app/official/lawd_codes.py (생성 파일, 직접 수정 금지)
       ../infra/data/lawd_sgg.csv (시군구 행만 추린 추적용 사본)

시군구 행: 코드 뒤 5자리 '00000'이고 3~5자리가 '000'이 아닌 행.
일반구(예: 수원시장안구)는 같은 시도 안에서 상위 시 이름(수원시)으로 시작하는 행으로 판별한다.
"""
import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def main(src: str) -> None:
    rows = list(csv.DictReader(open(src, encoding="utf-8-sig")))
    sido = {r["법정동코드"][:2]: r["시도명"] for r in rows if r["법정동코드"][2:] == "00000000"}
    sgg = [r for r in rows if r["법정동코드"].endswith("00000") and r["법정동코드"][2:5] != "000"]
    by_sido: dict[str, list[dict]] = {}
    for r in sgg:
        by_sido.setdefault(r["시도명"], []).append(r)
    entries = []
    for sd, lst in by_sido.items():
        names = [r["시군구명"] for r in lst]
        for r in lst:
            name = r["시군구명"]
            is_parent = any(n != name and n.startswith(name) for n in names)
            parent = next((p for p in names if p != name and name.startswith(p) and
                           any(n != p and n.startswith(p) for n in names)), None)
            gu = name[len(parent):] if parent else None
            entries.append((r["법정동코드"][:5], sd, name, parent, gu, is_parent, r["생성일자"]))
    entries.sort()
    out = HERE / "app" / "official" / "lawd_codes.py"
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write('"""시군구 법정동코드(LAWD_CD) — 자동 생성 파일, 직접 수정 금지.\n\n'
                f"원천: 공공데이터포털 '국토교통부_전국 법정동'(15063424) · 파일 {Path(src).name}\n"
                "재생성: python scripts/gen_lawd_codes.py <원본.csv>\n"
                '항목: (코드5, 시도명, 시군구명, 상위시명|None, 일반구명|None, 일반구보유시여부, 생성일자)\n"""\n\n')
        f.write(f"SOURCE = {Path(src).name!r}\n")
        f.write("SIDO = {\n" + "".join(f"    {k!r}: {v!r},\n" for k, v in sorted(sido.items())) + "}\n")
        f.write("SGG = [\n" + "".join(f"    {e!r},\n" for e in entries) + "]\n")
    data = HERE.parent / "infra" / "data"
    data.mkdir(parents=True, exist_ok=True)
    with open(data / "lawd_sgg.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["lawd_cd", "시도명", "시군구명", "상위시", "일반구", "일반구보유시", "생성일자"])
        w.writerows(entries)
    leaves = sum(1 for e in entries if not e[5])
    print(f"시도 {len(sido)} · 시군구 {len(entries)} (조회 단위 {leaves}, 일반구 보유 시 {len(entries) - leaves}) → {out}")


if __name__ == "__main__":
    main(sys.argv[1])

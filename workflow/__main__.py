"""命令行入口:python3 -m workflow [--data data] [--out out] [--as-of DATE] [--k 2]

默认 --as-of 取资料中最新的证据日期(补录收到日、复核发出日、版本发出日
的最大值),便于直接复现当前核验状态;传入历史日期可按当时证据原样回查。
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .estimate import DEFAULT_K, estimate
from .publish import descriptive_stats, verify_announced
from .rank import rank
from .reconcile import build_ledgers, common_scope_frames, mark_common_scope
from .report import (render_edition_review_md, render_ranking_md, write_audit,
                     write_reconciliation, write_undercount,
                     write_venue_estimates)
from .sources import Sources


def _default_as_of(sources: Sources) -> date:
    dates = [sp.received_at for sp in sources.supplements]
    dates += [rv.issued_at for rv in sources.reviews]
    dates += [ed.issued_at for ed in sources.editions if ed.issued_at]
    dates += [a.as_of for a in sources.announced]
    return max(dates)


def run(data_dir: str, out_dir: str, as_of: date | None, k: float) -> int:
    sources = Sources(data_dir)
    for notice in sources.notices:
        print(f"提示:{notice}")
    if as_of is None:
        as_of = _default_as_of(sources)
    print(f"证据截止 as_of = {as_of}")

    ledgers = build_ledgers(sources)
    common = common_scope_frames(sources)
    mark_common_scope(ledgers, common)
    closed_slots = sorted(
        {f"{f.day} {f.hour}时 {f.gate}" for f in sources.frames
         if f.scope == "core" and f.state == "closed"})

    # 联合榜(core 共同范围)
    estimation = estimate(sources, ledgers, common, as_of, k=k, scope="core")
    ranking = rank(estimation)
    for caveat in estimation.caveats:
        print(f"注意:{caveat}")

    # 已发版本核验
    verification = None
    issued = [ed for ed in sources.editions if ed.status == "issued"]
    for edition in issued:
        verification = verify_announced(edition, sources.announced, ranking)
        print(f"版本 {edition.edition} 核验:action={verification.action}, "
              f"determinable={verification.determinable}")
        for reason in verification.reasons:
            print(f"  - {reason}")

    # 场馆自用描述性统计(local 口径,各馆自身有效窗)
    local_estimation = estimate(sources, ledgers, common, as_of, k=k, scope="local")
    descriptive = descriptive_stats(local_estimation, ledgers, scope="local")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_reconciliation(out / "reconciliation.csv", ledgers)
    write_undercount(out / "undercount_by_stratum.csv", estimation)
    write_venue_estimates(out / "venue_estimates.csv", estimation)
    (out / "ranking_core.md").write_text(render_ranking_md(ranking),
                                         encoding="utf-8")
    (out / "edition_review.md").write_text(
        render_edition_review_md(sources, estimation, ranking, verification,
                                 descriptive, len(common), closed_slots),
        encoding="utf-8")
    write_audit(out / "audit.json", sources, estimation, ranking, verification,
                len(common))
    print(f"已写出 {out}/ reconciliation.csv, undercount_by_stratum.csv, "
          "venue_estimates.csv, ranking_core.md, edition_review.md, audit.json")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="workflow",
                                     description="分渠道漏计校准与客流排名工作流")
    parser.add_argument("--data", default="data", help="来源数据目录")
    parser.add_argument("--out", default="out", help="报表输出目录")
    parser.add_argument("--as-of", default=None,
                        help="证据截止日期 YYYY-MM-DD(默认取资料中最新证据日)")
    parser.add_argument("--k", type=float, default=DEFAULT_K,
                        help="可行总量的抽样半宽倍数(默认 2)")
    args = parser.parse_args(argv)
    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    return run(args.data, args.out, as_of, args.k)


if __name__ == "__main__":
    sys.exit(main())

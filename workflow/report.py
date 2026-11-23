"""报表渲染:把估计与核验结果写成可查的 CSV / Markdown / JSON。"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .estimate import EstimationResult
from .publish import (EditionVerification, VenueDescriptive, audit_record)
from .rank import RankingResult
from .reconcile import FrameLedger
from .sources import Sources


# --------------------------------------------------------------------- CSV
def write_reconciliation(path: Path, ledgers: dict[str, FrameLedger]) -> None:
    fields = ["frame", "venue", "day", "gate", "hour", "scope", "state",
              "in_common_scope", "scan_records", "scan_persons_gross",
              "rescan_records", "rescan_persons", "scan_persons_net",
              "scan_persons_eligible", "scan_persons_unknown",
              "households_eligible", "households_unknown",
              "manual", "manual_method", "manual_observed", "manual_shared_source",
              "supplement", "supplement_state", "supplement_verified", "notes"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for lid in sorted(ledgers):
            led = ledgers[lid]
            f = led.frame
            writer.writerow({
                "frame": lid, "venue": f.venue, "day": f.day.isoformat(),
                "gate": f.gate, "hour": f.hour, "scope": f.scope,
                "state": f.state,
                "in_common_scope": "yes" if led.in_common_scope else "no",
                "scan_records": led.scan_records,
                "scan_persons_gross": led.scan_persons_gross,
                "rescan_records": led.rescan_records,
                "rescan_persons": led.rescan_persons,
                "scan_persons_net": led.scan_persons_net,
                "scan_persons_eligible": led.scan_persons_eligible,
                "scan_persons_unknown": led.scan_persons_unknown,
                "households_eligible": led.households_eligible,
                "households_unknown": led.households_unknown,
                "manual": led.manual.manual if led.manual else "",
                "manual_method": led.manual.method if led.manual else "",
                "manual_observed": (led.manual.observed_people
                                    if led.manual and led.manual.observed_people is not None
                                    else ""),
                "manual_shared_source": led.manual.shared_source if led.manual else "",
                "supplement": led.supplement.batch if led.supplement else "",
                "supplement_state": led.supplement.state if led.supplement else "",
                "supplement_verified": (led.supplement.verified_people
                                        if led.supplement else ""),
                "notes": ";".join(led.notes),
            })


def write_undercount(path: Path, estimation: EstimationResult) -> None:
    """分门类×时窗的漏计与重计(馆级及全馆汇总)。"""
    fields = ["venue", "gate", "hour", "n_frames", "n_samples",
              "scan_persons_eligible", "scan_persons_unknown",
              "estimated_actual_mid", "undercount_mid", "undercount_rate",
              "rescan_persons_removed", "se", "flags"]
    rows = []
    rollups: dict[tuple[str, int], dict] = {}
    for st in estimation.strata:
        mid = estimation.r_mid
        est_mid = st.estimate_total(mid)
        under = est_mid - st.scan_total
        flags = []
        if st.teamx_obs > 0:
            flags.append("team-X")
        if not st.estimable:
            flags.append("no-sample")
        rows.append({
            "venue": st.venue, "gate": st.gate, "hour": st.hour,
            "n_frames": st.n_frames, "n_samples": st.n_samples,
            "scan_persons_eligible": st.scan_yes,
            "scan_persons_unknown": st.scan_unknown,
            "estimated_actual_mid": round(est_mid, 1),
            "undercount_mid": round(under, 1),
            "undercount_rate": round(under / st.scan_total, 3) if st.scan_total else "",
            "rescan_persons_removed": st.rescan_persons,
            "se": round(st.se, 1),
            "flags": "|".join(flags),
        })
        key = (st.gate, st.hour)
        agg = rollups.setdefault(key, {"scan": 0, "est": 0.0, "rescan": 0})
        agg["scan"] += st.scan_total
        agg["est"] += est_mid
        agg["rescan"] += st.rescan_persons
    for (gate, hour), agg in sorted(rollups.items()):
        under = agg["est"] - agg["scan"]
        rows.append({
            "venue": "ALL", "gate": gate, "hour": hour,
            "n_frames": "", "n_samples": "",
            "scan_persons_eligible": "", "scan_persons_unknown": "",
            "estimated_actual_mid": round(agg["est"], 1),
            "undercount_mid": round(under, 1),
            "undercount_rate": round(under / agg["scan"], 3) if agg["scan"] else "",
            "rescan_persons_removed": agg["rescan"],
            "se": "", "flags": "rollup",
        })
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_venue_estimates(path: Path, estimation: EstimationResult) -> None:
    """各馆总量区间与不确定分解(独立抽样/共依赖漏记/不可估分列)。"""
    fields = ["venue", "point_certified_mid", "structural_lo", "structural_hi",
              "feasible_lo", "feasible_hi",
              "certified_calibrated_mid", "unknown_eligibility_uplift",
              "sampling_halfwidth", "teamx_uplift_range",
              "lost_floor", "lost_upper_max", "non_estimable",
              "rescan_persons_removed", "se"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for name, est in sorted(estimation.venues.items()):
            mid = estimation.r_mid
            s_lo, s_hi = est.structural_interval(estimation.r_lo,
                                                 estimation.r_hi)
            known = est.certified_at(mid)
            unknown_uplift = est.unknown_uplift_at(mid)
            teamx_uplift = (est.certified_at(estimation.r_lo)
                            - est.certified_at(estimation.r_hi))
            lost_floor = sum(c.floor for c in est.lost)
            lost_upper = max((c.upper(estimation.r_lo) for c in est.lost),
                             default=0.0)
            non_est = ";".join(
                c.frame for c in est.lost if c.non_estimable) or (
                "no-sample-strata" if est.non_estimable_scan else "")
            writer.writerow({
                "venue": name,
                "point_certified_mid": round(est.point(mid), 1),
                "structural_lo": round(s_lo, 1),
                "structural_hi": round(s_hi, 1),
                "feasible_lo": round(s_lo - estimation.k * est.se, 1),
                "feasible_hi": round(s_hi + estimation.k * est.se, 1),
                "certified_calibrated_mid": round(known, 1),
                "unknown_eligibility_uplift": round(unknown_uplift, 1),
                "sampling_halfwidth": round(estimation.k * est.se, 1),
                "teamx_uplift_range": round(teamx_uplift, 1),
                "lost_floor": round(lost_floor, 1),
                "lost_upper_max": round(lost_upper, 1),
                "non_estimable": non_est,
                "rescan_persons_removed": est.rescan_persons,
                "se": round(est.se, 1),
            })


# ----------------------------------------------------------------- Markdown
def render_ranking_md(ranking: RankingResult) -> str:
    est = ranking.estimation
    lines = [
        "# 联合榜(core 共同范围)名次核验",
        "",
        f"- 证据截止:{est.as_of}",
        f"- 共源复核:{est.shared_source} 比例区间 "
        f"[{est.r_lo}, {est.r_hi}]"
        + (f"({est.review.review}:{est.review.reason})" if est.review else "(未复核)"),
        f"- 抽样半宽:±{est.k}·SE(层间独立合成)",
        "",
        "## 名次范围(只在稳定时给确定名次)",
        "",
        "| 场馆 | 点估计名次 | 名次范围 | 确定名次 | 点估计人次 | 可行总量区间 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in ranking.ranks:
        definite = str(r.best_rank) if r.definite else ""
        rng = f"{r.best_rank}" if r.best_rank == r.worst_rank else f"{r.best_rank}–{r.worst_rank}"
        lines.append(
            f"| {r.venue} | {r.point_rank} | {rng} | {definite or '—'} "
            f"| {r.point:.0f} | [{r.lo:.0f}, {r.hi:.0f}] |")
    lines += [
        "",
        "## 两两比较(差的标准误合成;共同比例 r 联合处理)",
        "",
        "| 比较 | 结论 | 结构差区间 | ±k·SE_D 后可行差 | SE_D | 联合调整 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    symbol = {">": "前者高于后者", "<": "前者低于后者", "~": "不可确定"}
    for p in ranking.pairwise:
        lines.append(
            f"| {p.venue} vs {p.other} | {symbol[p.relation]} "
            f"| [{p.struct_lo:.0f}, {p.struct_hi:.0f}] "
            f"| [{p.min_diff:.0f}, {p.max_diff:.0f}] "
            f"| {p.se_diff:.0f} "
            f"| {'是' if p.shared_adjustment else '否'} |")
    lines += [
        "",
        f"稳定两两对:{ranking.stable_pairs}/{ranking.total_pairs}。",
        "",
        "说明:A、B 的 team-X 共源复点按同一比例 r 校正,两馆总量同向移动,",
        "二者相互比较对 r 不敏感;它们与 C、D 的比较受 r 联合影响。",
        "两馆抽样误差相互独立,两两比较按 SE_D = √(SE_a² + SE_b²) 合成,",
        "不按区间角点相减(那会高估差的不确定)。",
    ]
    return "\n".join(lines) + "\n"


def render_edition_review_md(sources: Sources,
                             estimation: EstimationResult,
                             ranking: RankingResult,
                             verification: EditionVerification | None,
                             descriptive: list[VenueDescriptive],
                             common_count: int,
                             closed_slots: list[str]) -> str:
    lines = [
        "# 榜单版本核验与发布建议",
        "",
        f"证据截止:{estimation.as_of};共同范围 {common_count} 个窗"
        f"(core 口径,剔除未营业整槽:{'; '.join(closed_slots) or '无'})。",
        "",
        "## 时间线",
        "",
    ]
    events: list[tuple[str, str]] = []
    for sp in sources.supplements:
        events.append((sp.received_at.isoformat(),
                       f"补录 {sp.batch}({sp.frame},{sp.verified_people} 人次)"
                       f"收到,状态 {sp.state}"))
    for rv in sources.reviews:
        events.append((rv.issued_at.isoformat(),
                       f"共源复核 {rv.review}({rv.source})发出:"
                       f"比例 [{rv.min_ratio}, {rv.max_ratio}],{rv.reason}"))
    for ed in sources.editions:
        if ed.issued_at:
            events.append((ed.issued_at.isoformat(),
                           f"版本 {ed.edition}({ed.window_scope})发出"))
    for when, text in sorted(events):
        lines.append(f"- {when} — {text}")
    lines.append("")

    if verification is not None:
        action_text = {
            "keep": "原名次仍可确定,维持。",
            "correct": "原名次不可唯一确定,建议撤回确定名次并更正为名次范围。",
            "retract": "原名次与可行范围冲突,建议撤榜并按共同范围重发。",
        }[verification.action]
        lines += [
            f"## 已发版本 {verification.edition} 核验",
            "",
            "| 场馆 | 原名次 | 可行名次范围 | 点估计名次 | 结论 |",
            "| --- | --- | --- | --- | --- |",
        ]
        verdict_text = {"stable": "稳定", "within-range": "范围内但不可确定",
                        "conflict": "与可行范围冲突"}
        for c in verification.checks:
            rng = (f"{c.best_rank}" if c.best_rank == c.worst_rank
                   else f"{c.best_rank}–{c.worst_rank}")
            lines.append(f"| {c.venue} | {c.announced_rank} | {rng} "
                         f"| {c.point_rank} | {verdict_text[c.verdict]} |")
        lines += ["", f"结论:{action_text}", ""]
        for reason in verification.reasons:
            lines.append(f"- {reason}")
        lines += [
            "",
            "仍能采用的共同范围:统计期 core 门区、各馆同日同整点均在营业的窗、"
            "入园定义(已认定资格的实际入场人次,重扫仅保留首次)不变;"
            "lost 窗以已核证补录与故障复点为下限,未决补录不计入。",
            "",
        ]

    lines += [
        "## 调整性质区分(定稿前吸收现场说明)",
        "",
        "- 入口漏计修正(测量):重扫去重、比率校准、team-X 共源比例校正、"
        "confirmed 补录、lost 窗估计。",
        "- 到访真实变化(业务):门区未营业(D 2026-11-18 14 时整槽)不计入"
        "共同范围,属真实营业窗口差异,不作漏计补回。",
        "",
        "## 场馆自用描述性统计(可与联合榜不同发布状态)",
        "",
        "| 场馆 | 口径 | 核销已认定 | 资格未知 | 家庭组数(认定/未知) "
        "| 重计剔除 | 估计实到(中值) | 区间 | 备注 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for d in descriptive:
        lines.append(
            f"| {d.venue} | {d.scope} | {d.scan_persons_eligible} "
            f"| {d.scan_persons_unknown} "
            f"| {d.households_eligible}/{d.households_unknown} "
            f"| {d.rescan_persons} | {d.estimate_point:.0f} "
            f"| [{d.estimate_lo:.0f}, {d.estimate_hi:.0f}] "
            f"| {';'.join(d.notes)} |")
    lines += [
        "",
        "说明:描述性统计按各馆自身有效营业窗,口径与联合榜不同,",
        "不得并入联合榜比较;未决补录仅登记,不计入任何总量。",
        "",
        "## 拟议版本(待补证与定稿)",
        "",
        "- ED3(core,proposed):采用名次范围;确定名次仅在两两稳定后写入。",
        "- 待办:SP2 补录确认后 lost 窗 B04110 由不可估转为已核证,",
        "  名次范围可能收窄;编辑部接受共源复核后定稿。",
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------- JSON
def write_audit(path: Path, sources: Sources, estimation: EstimationResult,
                ranking: RankingResult, verification: EditionVerification | None,
                common_frames: int) -> None:
    record = audit_record(sources, estimation, ranking, verification, common_frames)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")

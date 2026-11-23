"""版本管理:已发榜单核验与更正、场馆自用描述性统计、拟议榜单。

原则:
- 已发出的名次及其口径原样保留、原样回查(announced_ranks 不改动,
  核验结果另存);
- 核验显示原名次不再可确定时,交付可查的更正/撤榜说明,并给出仍能
  采用的共同范围;
- 补证未到齐时,联合榜与场馆自用描述性统计可有不同发布状态;
- 每次定稿前可吸收现场新说明,并区分入口漏计修正与到访真实变化。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .estimate import EstimationResult
from .rank import RankingResult, UNKNOWN
from .sources import Announced, Edition, Sources


# ------------------------------------------------------------------ 核验结论
@dataclass
class AnnouncedRankCheck:
    venue: str
    announced_rank: int
    best_rank: int
    worst_rank: int
    point_rank: int
    verdict: str   # stable / within-range / conflict


@dataclass
class EditionVerification:
    edition: str
    as_of: date
    checks: list[AnnouncedRankCheck]
    determinable: bool          # 原名次是否仍可确定
    action: str                 # keep / correct / retract
    reasons: list[str] = field(default_factory=list)


def verify_announced(edition: Edition,
                     announced: list[Announced],
                     ranking: RankingResult) -> EditionVerification:
    """把已发名次对照当前可行名次范围,给出核验结论。"""
    ranks = {r.venue: r for r in ranking.ranks}
    checks: list[AnnouncedRankCheck] = []
    reasons: list[str] = []
    for line in sorted((a for a in announced if a.edition == edition.edition),
                       key=lambda a: a.rank):
        current = ranks.get(line.venue)
        if current is None:
            checks.append(AnnouncedRankCheck(
                line.venue, line.rank, 0, 0, 0, "conflict"))
            reasons.append(f"{line.venue} 不在当前共同范围内")
            continue
        if current.definite and current.best_rank == line.rank:
            verdict = "stable"
        elif current.best_rank <= line.rank <= current.worst_rank:
            verdict = "within-range"
        else:
            verdict = "conflict"
        checks.append(AnnouncedRankCheck(
            line.venue, line.rank, current.best_rank, current.worst_rank,
            current.point_rank, verdict))

    determinable = all(c.verdict == "stable" for c in checks) and all(
        r.definite for r in ranking.ranks)
    conflicts = [c for c in checks if c.verdict == "conflict"]
    vague = [c for c in checks if c.verdict == "within-range"]
    # 点估计顺序与原榜单相反的名次对(入口漏计修正可能改写顺序)。
    for first, second in zip(checks, checks[1:]):
        if first.point_rank > second.point_rank:
            reasons.append(
                f"点估计顺序与原榜单相反:{second.venue}(点估计第 "
                f"{second.point_rank})应在 {first.venue}(点估计第 "
                f"{first.point_rank})之前")
    if conflicts:
        reasons.append(
            "原名次落在可行范围之外: "
            + ", ".join(f"{c.venue}(原{c.announced_rank},可行{c.best_rank}-{c.worst_rank})"
                        for c in conflicts))
    if vague:
        reasons.append(
            "原名次在可行范围内但不可唯一确定: "
            + ", ".join(f"{c.venue}(原{c.announced_rank},可行{c.best_rank}-{c.worst_rank})"
                        for c in vague))
    if ranking.stable_pairs < ranking.total_pairs:
        reasons.append(
            f"两两比较仅 {ranking.stable_pairs}/{ranking.total_pairs} 对稳定")

    if determinable:
        action = "keep"
    elif conflicts:
        action = "retract"
    else:
        action = "correct"
    return EditionVerification(edition.edition, ranking.estimation.as_of,
                               checks, determinable, action, reasons)


# ------------------------------------------------------------------ 描述性统计
@dataclass
class VenueDescriptive:
    venue: str
    scope: str
    scan_persons_eligible: int
    scan_persons_unknown: int
    households_eligible: int
    households_unknown: int
    rescan_persons: int
    estimate_point: float
    estimate_lo: float
    estimate_hi: float
    pending_supplements: int      # 未决补录人次(登记不计入)
    lost_frames: int
    notes: list[str] = field(default_factory=list)


def descriptive_stats(estimation: EstimationResult,
                      ledgers, scope: str) -> list[VenueDescriptive]:
    """场馆自用描述性统计:各馆自身有效窗,可与联合榜不同发布状态。"""
    out: list[VenueDescriptive] = []
    for name, est in sorted(estimation.venues.items()):
        frames = [led for led in ledgers.values()
                  if led.frame.venue == name and led.frame.scope == scope
                  and led.frame.state == "available"]
        eligible = sum(led.scan_persons_eligible for led in frames)
        unknown = sum(led.scan_persons_unknown for led in frames)
        hh_yes = sum(led.households_eligible for led in frames)
        hh_unk = sum(led.households_unknown for led in frames)
        rescan = sum(led.rescan_persons for led in frames)
        pending = sum(c.pending_supplement or 0 for c in est.lost)
        lost = sum(1 for led in ledgers.values()
                   if led.frame.venue == name and led.frame.scope == scope
                   and led.frame.state == "lost")
        lo, hi = est.structural_interval(estimation.r_lo, estimation.r_hi)
        lo -= estimation.k * est.se
        hi += estimation.k * est.se
        notes: list[str] = []
        if pending:
            notes.append(f"补录 {pending} 人次尚未确认,未计入")
        if est.non_estimable_scan:
            notes.append(f"{est.non_estimable_scan} 核销人次所在层无独立样本,未计入")
        out.append(VenueDescriptive(
            name, scope, eligible, unknown, hh_yes, hh_unk, rescan,
            est.point(estimation.r_mid),
            lo, hi, pending, lost, notes))
    return out


# ------------------------------------------------------------------ 审计
def audit_record(sources: Sources, estimation: EstimationResult,
                 ranking: RankingResult,
                 verification: EditionVerification | None,
                 common_frames: int) -> dict:
    """机器可查的审计记录:口径、证据截止、结果与结论。"""
    est = estimation
    record = {
        "as_of": est.as_of.isoformat(),
        "input_digest": sources.digest(),
        "common_scope": {
            "scope": "core",
            "frames": common_frames,
            "rule": "core 口径内各馆同日同整点同门区均在营业的窗;closed 整槽剔除",
        },
        "uncertainty": {
            "sampling_halfwidth_k": est.k,
            "shared_source": est.shared_source,
            "shared_ratio_range": [est.r_lo, est.r_hi],
            "review": est.review.review if est.review else None,
        },
        "venues": {
            name: {
                "point": round(v.point(est.r_mid), 1),
                "structural_interval": [round(x, 1) for x in v.structural_interval(
                    est.r_lo, est.r_hi)],
                "interval_with_sampling": [
                    round(v.structural_interval(est.r_lo, est.r_hi)[0] - est.k * v.se, 1),
                    round(v.structural_interval(est.r_lo, est.r_hi)[1] + est.k * v.se, 1)],
                "unknown_eligibility_uplift": round(v.unknown_uplift_at(est.r_mid), 1),
                "se": round(v.se, 1),
                "rescan_persons_removed": v.rescan_persons,
                "lost_components": [
                    {"frame": c.frame, "floor": c.floor,
                     "confirmed": c.confirmed_supplement,
                     "pending": c.pending_supplement,
                     "non_estimable": c.non_estimable}
                    for c in v.lost],
                "non_estimable_scan": v.non_estimable_scan,
            }
            for name, v in sorted(est.venues.items())
        },
        "ranks": [
            {"venue": r.venue, "point_rank": r.point_rank,
             "rank_range": [r.best_rank, r.worst_rank], "definite": r.definite}
            for r in ranking.ranks
        ],
        "pairwise_stable": f"{ranking.stable_pairs}/{ranking.total_pairs}",
        "caveats": est.caveats,
    }
    if verification is not None:
        record["verification"] = {
            "edition": verification.edition,
            "determinable": verification.determinable,
            "action": verification.action,
            "reasons": verification.reasons,
            "checks": [
                {"venue": c.venue, "announced": c.announced_rank,
                 "feasible": [c.best_rank, c.worst_rank], "verdict": c.verdict}
                for c in verification.checks
            ],
        }
    return record

"""在同一组可行总量上求名次:名次范围优先,稳定才写确定名次。

排名量 = 已认定资格口径的校准人次(资格未达人次无口径支撑,不悄悄计入,
只在估计报表中单列)。可行总量的不确定分量:

- 独立抽样:各馆 ±k·SE;两两比较按差的标准误 SE_D = √(SE_a² + SE_b²)
  合并(两馆样本独立,方差相加,不用区间角点相减那种过保守做法);
- 共依赖漏记:team-X 共同比例 r ∈ [r_lo, r_hi]。A、B 共用同一个 r,
  比较时两馆取同一 r(差关于 1/r 线性,检查端点),不假设每对名次
  的误差彼此独立;A/B 与 C/D 的比较中 r 只作用于 A、B;
- 不可估范围:lost 窗已核证下限与参照上限进入结构差;pending 补录
  与资格未达人次不进排名量。

名次规则:可比人次从高到低;点估计同值并列并按竞赛名次编号。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .estimate import EstimationResult, VenueEstimate

ABOVE = ">"
BELOW = "<"
UNKNOWN = "~"


@dataclass
class PairwiseResult:
    venue: str
    other: str
    relation: str            # ABOVE / BELOW / UNKNOWN(从 venue 看 other)
    struct_lo: float         # 结构差下界(未含抽样半宽)
    struct_hi: float         # 结构差上界
    se_diff: float           # 差的标准误(独立抽样合成)
    min_diff: float          # 可行差下界(含 ±k·SE_D)
    max_diff: float          # 可行差上界
    shared_adjustment: bool  # 是否受共同比例 r 联合影响

    @property
    def separation(self) -> float:
        """结构差中点相当于多少个 SE_D(显著性参考)。"""
        if self.se_diff == 0:
            return math.inf
        mid = (self.struct_lo + self.struct_hi) / 2
        return mid / self.se_diff


@dataclass
class VenueRank:
    venue: str
    point: float
    lo: float
    hi: float
    best_rank: int
    worst_rank: int
    point_rank: int        # 点估计的竞赛名次
    definite: bool


@dataclass
class RankingResult:
    estimation: EstimationResult
    pairwise: list[PairwiseResult]
    ranks: list[VenueRank]
    stable_pairs: int
    total_pairs: int


def compare(est_a: VenueEstimate, est_b: VenueEstimate,
            r_lo: float, r_hi: float, k: float,
            shared: bool) -> PairwiseResult:
    """两馆可行差检验。shared=True 时两馆共用同一 r(联合影响)。"""
    if shared:
        # 差关于 1/r 线性,端点取极值;两馆取同一 r。
        candidates_lo, candidates_hi = [], []
        for r in (r_lo, r_hi):
            candidates_lo.append(est_a.certified_at(r) - est_b.certified_hi_at(r))
            candidates_hi.append(est_a.certified_hi_at(r) - est_b.certified_at(r))
        struct_lo, struct_hi = min(candidates_lo), max(candidates_hi)
    else:
        # r 只作用于有共源样本的一方,双方各自扫端点。
        struct_lo = (min(est_a.certified_at(r) for r in (r_lo, r_hi))
                     - max(est_b.certified_hi_at(r) for r in (r_lo, r_hi)))
        struct_hi = (max(est_a.certified_hi_at(r) for r in (r_lo, r_hi))
                     - min(est_b.certified_at(r) for r in (r_lo, r_hi)))

    se_diff = math.sqrt(est_a.se * est_a.se + est_b.se * est_b.se)
    min_diff = struct_lo - k * se_diff
    max_diff = struct_hi + k * se_diff
    if min_diff > 0:
        relation = ABOVE
    elif max_diff < 0:
        relation = BELOW
    else:
        relation = UNKNOWN
    return PairwiseResult(est_a.venue, est_b.venue, relation,
                          struct_lo, struct_hi, se_diff,
                          min_diff, max_diff, shared)


def competition_ranks(points: dict[str, float]) -> dict[str, int]:
    """竞赛名次(1224):同值并列,后续名次跳号。"""
    order = sorted(points, key=lambda v: (-points[v], v))
    ranks: dict[str, int] = {}
    for idx, venue in enumerate(order):
        if idx > 0 and points[venue] == points[order[idx - 1]]:
            ranks[venue] = ranks[order[idx - 1]]
        else:
            ranks[venue] = idx + 1
    return ranks


def rank(estimation: EstimationResult) -> RankingResult:
    venues = estimation.venues
    names = sorted(venues)
    r_lo, r_hi, k = estimation.r_lo, estimation.r_hi, estimation.k

    # 各馆是否受共同比例影响(有该来源的复点样本)。
    affected = {
        name: any(st.teamx_obs > 0 for st in venues[name].strata)
        for name in names
    }

    pairwise: list[PairwiseResult] = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            shared = affected[a] and affected[b]
            pairwise.append(compare(venues[a], venues[b], r_lo, r_hi, k, shared))

    # 名次范围:best = 1 + 确定高于己者数;worst = 1 + 可能高于己者数。
    relation = {(p.venue, p.other): p for p in pairwise}
    ranks: list[VenueRank] = []
    points = {name: venues[name].point(estimation.r_mid) for name in names}
    point_ranks = competition_ranks(points)
    for name in names:
        definitely_above = possibly_above = 0
        for other in names:
            if other == name:
                continue
            p = relation.get((name, other)) or relation.get((other, name))
            if p is None:
                continue
            rel = p.relation if p.venue == name else (
                ABOVE if p.relation == BELOW else
                BELOW if p.relation == ABOVE else UNKNOWN)
            if rel == BELOW:
                definitely_above += 1
            if rel != ABOVE:
                possibly_above += 1
        env_lo, env_hi = venues[name].structural_interval(r_lo, r_hi)
        ranks.append(VenueRank(
            venue=name, point=points[name],
            lo=env_lo - k * venues[name].se,
            hi=env_hi + k * venues[name].se,
            best_rank=1 + definitely_above,
            worst_rank=1 + possibly_above,
            point_rank=point_ranks[name],
            definite=(definitely_above == possibly_above)))

    stable = sum(1 for p in pairwise if p.relation != UNKNOWN)
    return RankingResult(estimation=estimation, pairwise=pairwise,
                         ranks=sorted(ranks, key=lambda r: (r.best_rank, r.worst_rank)),
                         stable_pairs=stable, total_pairs=len(pairwise))

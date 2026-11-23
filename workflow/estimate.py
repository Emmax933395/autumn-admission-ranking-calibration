"""分门类×时窗的漏计、重计与真实亲子人次估计。

估计框架(仅标准库):

- 层:馆 × 门区 × 整点。层内以 random 复点为独立整窗抽样(等机会 p),
  用核销人次作辅助变量的比率估计校准闸机漏计:
      ρ̂_s = Σ 复点人数(校正后) / Σ 被抽窗核销人次
      T̂_s = 层核销人次合计 × ρ̂_s
- team-X 共源复点按 shared_review 的共同允许比例 r 校正(人数 ÷ r);
  r 是 A、B 两馆同一个未知参数,不按各馆独立误差处理。
- 抽样方差:层内残差 e_i = m_i − ρ̂·x_i,残差方差在同馆同门区内跨层汇集,
  层总量标准误 SE_s = X_s·√[(1−n/N)·s²/(n·x̄²)],馆合计按层间独立合成。
- 资格未达人次不填成一组:以 [已认定, 已认定+未知] 区间进入总量。
- lost 窗:营业中但记录丢失,单独成项——confirmed 补录与故障复点给出
  已核证下限,上限取同层单窗估计实际量的最大值(参照界,标注不可估部分);
  pending 补录不计入联合榜,只在场馆自用描述中登记。
- closed 窗:非有效营业时间,整槽(day×hour×gate)对所有馆剔除出共同范围。

输出把三类不确定分开:独立抽样(±k·SE,k 默认 2)、共依赖漏记(r 区间)、
不可估范围(lost 窗参照界与 pending 补录)。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

from .reconcile import FrameLedger
from .sources import Review, Sources

DEFAULT_K = 2.0  # 可行总量的抽样半宽倍数(逐层约 95% 名义覆盖)


# ---------------------------------------------------------------------- 复核
def applicable_review(reviews: list[Review], source: str, as_of: date) -> Review | None:
    """截至 as_of 已发出、适用于该共同来源的最新复核(后发覆盖先发)。"""
    visible = [r for r in reviews if r.source == source and r.issued_at <= as_of]
    if not visible:
        return None
    return max(visible, key=lambda r: (r.issued_at, r.review))


# ---------------------------------------------------------------------- 层
@dataclass
class StratumEstimate:
    """馆×门区×整点层的比率校准估计。"""

    venue: str
    gate: str
    hour: int
    n_frames: int = 0          # 层内可估计窗数(available)
    n_samples: int = 0         # 层内 random 可用复点数
    scan_yes: int = 0          # 层内已认定亲子核销人次
    scan_unknown: int = 0      # 层内资格未知核销人次
    rescan_persons: int = 0    # 层内重计人次(去重剔除)
    plain_obs: float = 0.0     # 无共源标记的复点人数合计
    teamx_obs: float = 0.0     # team-X 复点人数合计(未校正)
    sample_scan: int = 0       # 被抽窗的核销人次合计
    max_frame_scan: int = 0    # 层内单窗核销人次最大値(lost 窗参照界用)
    residuals: list[float] = field(default_factory=list)
    se: float = 0.0            # 层总量估计标准误(汇集残差后回填)
    estimable: bool = True     # 是否有可用独立样本

    @property
    def scan_total(self) -> int:
        return self.scan_yes + self.scan_unknown

    def rho(self, r: float) -> float:
        """共源比例 r 下的层校准比。"""
        if not self.estimable or self.sample_scan == 0:
            return 1.0
        return (self.plain_obs + self.teamx_obs / r) / self.sample_scan

    def estimate_yes(self, r: float) -> float:
        return self.scan_yes * self.rho(r)

    def estimate_total(self, r: float) -> float:
        return self.scan_total * self.rho(r)


@dataclass
class LostFrameComponent:
    """lost 窗(营业中记录丢失)的单独组成。"""

    frame: str
    venue: str
    gate: str
    hour: int
    floor: float                 # 已核证下限(confirmed 补录 / 故障复点)
    upper_at: object             # 上限函数 r -> float(同层参照界)
    confirmed_supplement: int | None = None
    pending_supplement: int | None = None
    incident_observed: int | None = None
    non_estimable: bool = False  # 无 confirmed 凭证:不可估部分单列

    def upper(self, r: float) -> float:
        return self.upper_at(r)


@dataclass
class VenueEstimate:
    venue: str
    strata: list[StratumEstimate]
    lost: list[LostFrameComponent]
    se: float                       # 抽样合成标准误(层间独立)
    rescan_persons: int             # 重计人次(共同范围)
    non_estimable_scan: int = 0     # 无独立样本层的核销人次(只登记不计入)
    caveats: list[str] = field(default_factory=list)

    def _estimable(self) -> list[StratumEstimate]:
        return [s for s in self.strata if s.estimable]

    def certified_at(self, r: float) -> float:
        """已认定资格口径的校准总量(含 lost 窗已核证下限)。

        这是联合榜的排名量:资格未达人次没有口径支撑,不悄悄计入,
        只在 unknown_uplift 单列。
        """
        return (sum(s.estimate_yes(r) for s in self._estimable())
                + sum(c.floor for c in self.lost))

    def certified_hi_at(self, r: float) -> float:
        """已认定口径上界:lost 窗参照上限替代已核证下限。"""
        return (sum(s.estimate_yes(r) for s in self._estimable())
                + sum(c.upper(r) for c in self.lost))

    def unknown_uplift_at(self, r: float) -> float:
        """资格未达人次的校准量(单列,不进排名量)。"""
        return sum(s.estimate_total(r) - s.estimate_yes(r)
                   for s in self._estimable())

    def structural_interval(self, r_lo: float, r_hi: float
                            ) -> tuple[float, float]:
        """结构可行区间(排名用):共源比例与 lost 窗范围,不含抽样半宽。"""
        lo = min(self.certified_at(r) for r in (r_lo, r_hi))
        hi = max(self.certified_hi_at(r) for r in (r_lo, r_hi))
        return lo, hi

    def point(self, r_mid: float) -> float:
        """中心估计:已认定口径、r 取复核区间中值(不填资格未知)。"""
        return self.certified_at(r_mid)


@dataclass
class EstimationResult:
    as_of: date
    k: float
    r_lo: float
    r_hi: float
    review: Review | None           # 适用的共源复核(无则 None)
    shared_source: str
    venues: dict[str, VenueEstimate]
    strata: list[StratumEstimate]   # 全部层(含各馆,供分门类×时窗报表)
    caveats: list[str] = field(default_factory=list)

    @property
    def r_mid(self) -> float:
        return (self.r_lo + self.r_hi) / 2


# ---------------------------------------------------------------------- 估计
def estimate(sources: Sources,
             ledgers: dict[str, FrameLedger],
             common: set[str],
             as_of: date,
             k: float = DEFAULT_K,
             scope: str = "core",
             shared_source: str = "team-X") -> EstimationResult:
    """对指定口径(core 联合榜 / local 场馆自用)做窗级校准估计。

    scope="core" 时只在共同范围 common 内估计;scope="local" 时按各馆
    自身有效营业窗(available)估计,供场馆自用描述性统计。
    """
    review = applicable_review(sources.reviews, shared_source, as_of)
    if review is not None:
        r_lo, r_hi = review.min_ratio, review.max_ratio
    else:
        r_lo = r_hi = 1.0

    caveats: list[str] = []
    if review is None and any(m.shared_source == shared_source
                              for m in sources.manuals):
        caveats.append(
            f"截至 {as_of} 尚无已发出的 {shared_source} 共源复核,"
            "共依赖漏记按 r=1 处理并标记未复核")

    # ---- 层划分 ----------------------------------------------------------
    if scope == "core":
        member = {f for f in common}
    else:  # local:各馆自身有效窗,不做共同范围交集
        member = {lid for lid, led in ledgers.items()
                  if led.frame.scope == scope
                  and led.frame.state in ("available", "lost")}

    strata: dict[tuple[str, str, int], StratumEstimate] = {}
    for lid in sorted(member):
        led = ledgers[lid]
        f = led.frame
        if f.scope != scope:
            continue
        if f.state == "closed":
            continue
        if f.state == "lost":
            continue  # lost 窗单独成项,不进比率估计总体
        key = (f.venue, f.gate, f.hour)
        st = strata.setdefault(key, StratumEstimate(f.venue, f.gate, f.hour))
        st.n_frames += 1
        st.scan_yes += led.scan_persons_eligible
        st.scan_unknown += led.scan_persons_unknown
        st.rescan_persons += led.rescan_persons
        st.max_frame_scan = max(st.max_frame_scan, led.scan_persons_net)

    # ---- 复点样本 ---------------------------------------------------------
    r_mid = (r_lo + r_hi) / 2
    for manual in sources.manuals:
        if manual.method != "random" or manual.state != "usable":
            continue
        if manual.frame not in member:
            continue
        led = ledgers[manual.frame]
        f = led.frame
        if f.scope != scope or f.state != "available":
            continue
        key = (f.venue, f.gate, f.hour)
        st = strata.get(key)
        if st is None:
            continue
        st.n_samples += 1
        st.sample_scan += led.scan_persons_net
        if manual.shared_source == shared_source:
            st.teamx_obs += manual.observed_people
        else:
            st.plain_obs += manual.observed_people

    for st in strata.values():
        if st.n_samples == 0 or st.sample_scan == 0:
            st.estimable = False
            caveats.append(
                f"层 {st.venue}/{st.gate}/{st.hour} 无可用独立样本,标记不可估")

    # ---- 残差与汇集方差(在 r_mid 处取值) ---------------------------------
    pools: dict[tuple[str, str], list[float]] = {}
    for manual in sources.manuals:
        if manual.method != "random" or manual.state != "usable":
            continue
        if manual.frame not in member:
            continue
        led = ledgers[manual.frame]
        f = led.frame
        if f.scope != scope or f.state != "available":
            continue
        st = strata.get((f.venue, f.gate, f.hour))
        if st is None or not st.estimable:
            continue
        observed = manual.observed_people
        if manual.shared_source == shared_source:
            observed = observed / r_mid
        residual = observed - st.rho(r_mid) * led.scan_persons_net
        st.residuals.append(residual)
        pools.setdefault((f.venue, f.gate), []).append(residual)

    pooled_var: dict[tuple[str, str], float] = {}
    for key, residuals in pools.items():
        df = sum(len(strata[s].residuals) - 1 for s in strata
                 if (strata[s].venue, strata[s].gate) == key
                 and strata[s].estimable and strata[s].n_samples > 1)
        if df > 0:
            pooled_var[key] = sum(e * e for e in residuals) / df

    for st in strata.values():
        if not st.estimable:
            continue
        key = (st.venue, st.gate)
        n = st.n_samples
        if n < 2 or key not in pooled_var:
            st.se = 0.0
            st_caveat = (f"层 {st.venue}/{st.gate}/{st.hour} 样本不足,"
                         "抽样标准误按 0 处理并标记")
            caveats.append(st_caveat)
            continue
        xbar = st.sample_scan / n
        if xbar == 0:
            st.se = 0.0
            continue
        var_rho = (1 - n / st.n_frames) * pooled_var[key] / (n * xbar * xbar)
        st.se = st.scan_total * math.sqrt(max(var_rho, 0.0))

    # ---- lost 窗组成 -------------------------------------------------------
    supplements_by_frame: dict[str, list] = {}
    for sp in sources.supplements:
        if sp.received_at <= as_of:
            supplements_by_frame.setdefault(sp.frame, []).append(sp)

    lost_components: dict[str, list[LostFrameComponent]] = {}
    for lid in sorted(member):
        led = ledgers[lid]
        f = led.frame
        if f.state != "lost":
            continue
        key = (f.venue, f.gate, f.hour)
        st = strata.get(key)
        max_scan = st.max_frame_scan if st else 0
        rho_at = st.rho if st and st.estimable else (lambda r: 1.0)

        confirmed = pending = None
        for sp in supplements_by_frame.get(lid, []):
            if sp.state == "confirmed":
                confirmed = (confirmed or 0) + sp.verified_people
            else:
                pending = (pending or 0) + sp.verified_people
        incident_obs = None
        if led.manual and led.manual.method == "incident" and led.manual.observed_people is not None:
            # 故障复点只作下限佐证,不按独立样本放大,也不做共源校正(保守)。
            incident_obs = led.manual.observed_people

        floor = max(v for v in (confirmed or 0, incident_obs or 0, 0))
        non_estimable = confirmed is None
        component = LostFrameComponent(
            frame=lid, venue=f.venue, gate=f.gate, hour=f.hour,
            floor=float(floor),
            upper_at=lambda r, ms=max_scan, rho=rho_at: ms * rho(r),
            confirmed_supplement=confirmed,
            pending_supplement=pending,
            incident_observed=incident_obs,
            non_estimable=non_estimable)
        lost_components.setdefault(f.venue, []).append(component)
        if non_estimable:
            caveats.append(
                f"lost 窗 {lid} 无 confirmed 补录,不可估范围单列"
                f"(故障复点下限 {incident_obs},pending 补录 {pending})")

    # ---- 馆合计 -------------------------------------------------------------
    venues: dict[str, VenueEstimate] = {}
    venue_names = sorted({f.venue for f in sources.frames})
    for venue in venue_names:
        v_strata = [s for s in strata.values() if s.venue == venue]
        v_lost = lost_components.get(venue, [])
        se = math.sqrt(sum(s.se * s.se for s in v_strata if s.estimable))
        rescan = sum(s.rescan_persons for s in v_strata)
        non_estimable_scan = sum(s.scan_total for s in v_strata if not s.estimable)
        venues[venue] = VenueEstimate(venue, v_strata, v_lost, se, rescan,
                                      non_estimable_scan)

    return EstimationResult(as_of=as_of, k=k, r_lo=r_lo, r_hi=r_hi,
                            review=review, shared_source=shared_source,
                            venues=venues,
                            strata=sorted(strata.values(),
                                          key=lambda s: (s.venue, s.gate, s.hour)),
                            caveats=caveats)

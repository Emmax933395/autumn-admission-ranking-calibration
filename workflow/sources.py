"""载入并校验 data/ 下的来源表。

只依赖标准库。所有记录读成不可变 dataclass,日期为 datetime.date。
校验覆盖:记录键唯一、跨表引用完整、重扫关联、票种与门区口径一致、
数值域(抽样概率、人数、比例)。校验失败抛出 ValueError 并列出全部问题。
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FRAME_STATES = ("available", "lost", "closed")
SCOPES = ("core", "local")
COUNT_UNITS = ("household", "person")
GATES = ("north", "kids", "group")
MANUAL_METHODS = ("random", "incident")
TICKETS = ("bundle", "child", "group")
ELIGIBILITY = ("yes", "unknown")
SUPPLEMENT_STATES = ("confirmed", "pending")
EDITION_STATUSES = ("issued", "draft", "proposed")

# 门区与票种的口径对应:north 为家庭套票,kids 为儿童票,group 为团体票。
GATE_TICKET = {"north": "bundle", "kids": "child", "group": "group"}


@dataclass(frozen=True)
class Frame:
    frame: str
    venue: str
    day: date
    gate: str
    hour: int
    scope: str
    state: str
    count_unit: str


@dataclass(frozen=True)
class Manual:
    manual: str
    frame: str
    venue: str
    method: str
    probability: float | None
    observed_people: int | None
    shared_source: str
    state: str


@dataclass(frozen=True)
class Scan:
    scan: str
    frame: str
    ticket: str
    family_size: int
    rescan_of: str
    family_eligible: str


@dataclass(frozen=True)
class Supplement:
    batch: str
    frame: str
    manual: str
    verified_people: int
    received_at: date
    state: str


@dataclass(frozen=True)
class Review:
    review: str
    source: str
    min_ratio: float
    max_ratio: float
    issued_at: date
    reason: str


@dataclass(frozen=True)
class Edition:
    edition: str
    period_lo: date
    period_hi: date
    window_scope: str
    status: str
    audiences: tuple[str, ...]
    issued_at: date | None


@dataclass(frozen=True)
class Announced:
    edition: str
    venue: str
    rank: int
    as_of: date


def _day(text: str, where: str, problems: list[str]) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        problems.append(f"{where}: 非法日期 {text!r}")
        return None


def _int(text: str, where: str, problems: list[str]) -> int | None:
    try:
        return int(text)
    except ValueError:
        problems.append(f"{where}: 非法整数 {text!r}")
        return None


def _float(text: str, where: str, problems: list[str]) -> float | None:
    try:
        return float(text)
    except ValueError:
        problems.append(f"{where}: 非法数值 {text!r}")
        return None


def _read(data_dir: Path, name: str) -> list[dict[str, str]]:
    with (data_dir / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class Sources:
    """全部来源表及校验结果。"""

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        problems: list[str] = []
        self.frames = self._load_frames(problems)
        self.manuals = self._load_manuals(problems)
        self.scans = self._load_scans(problems)
        self.supplements = self._load_supplements(problems)
        self.reviews = self._load_reviews(problems)
        self.editions = self._load_editions(problems)
        self.announced = self._load_announced(problems)
        self._cross_check(problems)
        if problems:
            raise ValueError("来源数据校验失败:\n" + "\n".join(f"- {p}" for p in problems))
        self.frame_by_id = {f.frame: f for f in self.frames}
        self.manual_by_id = {m.manual: m for m in self.manuals}
        self.scan_by_id = {s.scan: s for s in self.scans}
        # 信息性提示(不阻断):跨入口重扫、重扫链。
        self.notices = self._collect_notices()

    # ------------------------------------------------------------------ load
    def _load_frames(self, problems: list[str]) -> list[Frame]:
        out, seen = [], set()
        for row in _read(self.data_dir, "entrance_windows"):
            where = f"entrance_windows[{row['frame']}]"
            day = _day(row["day"], where, problems)
            hour = _int(row["hour"], where, problems)
            if row["frame"] in seen:
                problems.append(f"{where}: frame 重复")
            seen.add(row["frame"])
            if row["state"] not in FRAME_STATES:
                problems.append(f"{where}: 未知 state {row['state']!r}")
            if row["scope"] not in SCOPES:
                problems.append(f"{where}: 未知 scope {row['scope']!r}")
            if row["count_unit"] not in COUNT_UNITS:
                problems.append(f"{where}: 未知 count_unit {row['count_unit']!r}")
            if row["gate"] not in GATES:
                problems.append(f"{where}: 未知 gate {row['gate']!r}")
            if day is None or hour is None:
                continue
            out.append(Frame(row["frame"], row["venue"], day, row["gate"], hour,
                             row["scope"], row["state"], row["count_unit"]))
        return out

    def _load_manuals(self, problems: list[str]) -> list[Manual]:
        out, seen = [], set()
        for row in _read(self.data_dir, "manual_windows"):
            where = f"manual_windows[{row['manual']}]"
            if row["manual"] in seen:
                problems.append(f"{where}: manual 重复")
            seen.add(row["manual"])
            if row["method"] not in MANUAL_METHODS:
                problems.append(f"{where}: 未知 method {row['method']!r}")
            prob = None
            if row["sampling_probability"]:
                prob = _float(row["sampling_probability"], where, problems)
                if prob is not None and not 0 < prob <= 1:
                    problems.append(f"{where}: 抽样概率越界 {prob}")
            if row["method"] == "random" and prob is None:
                problems.append(f"{where}: random 复点缺少抽样概率")
            if row["method"] == "incident" and prob is not None:
                problems.append(f"{where}: incident 复点不应有抽样概率")
            observed = None
            if row["observed_people"]:
                observed = _int(row["observed_people"], where, problems)
                if observed is not None and observed < 0:
                    problems.append(f"{where}: 复点人数为负")
            if row["state"] == "usable" and observed is None:
                problems.append(f"{where}: 可用复点缺少观测人数")
            out.append(Manual(row["manual"], row["frame"], row["venue"], row["method"],
                              prob, observed, row["shared_source"], row["state"]))
        return out

    def _load_scans(self, problems: list[str]) -> list[Scan]:
        out, seen = [], set()
        for row in _read(self.data_dir, "scans"):
            where = f"scans[{row['scan']}]"
            if row["scan"] in seen:
                problems.append(f"{where}: scan 重复")
            seen.add(row["scan"])
            size = _int(row["family_size"], where, problems)
            if size is not None and size < 1:
                problems.append(f"{where}: family_size 小于 1")
            if row["ticket"] not in TICKETS:
                problems.append(f"{where}: 未知 ticket {row['ticket']!r}")
            if row["family_eligible"] not in ELIGIBILITY:
                problems.append(f"{where}: 未知 family_eligible {row['family_eligible']!r}")
            if size is None:
                continue
            out.append(Scan(row["scan"], row["frame"], row["ticket"], size,
                            row["rescan_of"], row["family_eligible"]))
        return out

    def _load_supplements(self, problems: list[str]) -> list[Supplement]:
        out, seen = [], set()
        for row in _read(self.data_dir, "supplement"):
            where = f"supplement[{row['batch']}]"
            if row["batch"] in seen:
                problems.append(f"{where}: batch 重复")
            seen.add(row["batch"])
            people = _int(row["verified_people"], where, problems)
            day = _day(row["received_at"], where, problems)
            if people is not None and people < 0:
                problems.append(f"{where}: 补录人数为负")
            if row["state"] not in SUPPLEMENT_STATES:
                problems.append(f"{where}: 未知 state {row['state']!r}")
            if people is None or day is None:
                continue
            out.append(Supplement(row["batch"], row["frame"], row["manual"],
                                  people, day, row["state"]))
        return out

    def _load_reviews(self, problems: list[str]) -> list[Review]:
        out, seen = [], set()
        for row in _read(self.data_dir, "shared_review"):
            where = f"shared_review[{row['review']}]"
            if row["review"] in seen:
                problems.append(f"{where}: review 重复")
            seen.add(row["review"])
            lo = _float(row["min_ratio"], where, problems)
            hi = _float(row["max_ratio"], where, problems)
            day = _day(row["issued_at"], where, problems)
            if lo is not None and hi is not None and not 0 < lo <= hi:
                problems.append(f"{where}: 比例区间非法 [{lo}, {hi}]")
            if lo is None or hi is None or day is None:
                continue
            out.append(Review(row["review"], row["source"], lo, hi, day, row["reason"]))
        return out

    def _load_editions(self, problems: list[str]) -> list[Edition]:
        out, seen = [], set()
        for row in _read(self.data_dir, "planned_distribution"):
            where = f"planned_distribution[{row['edition']}]"
            if row["edition"] in seen:
                problems.append(f"{where}: edition 重复")
            seen.add(row["edition"])
            lo = _day(row["period_lo"], where, problems)
            hi = _day(row["period_hi"], where, problems)
            if lo is not None and hi is not None and lo > hi:
                problems.append(f"{where}: 期间起止倒置")
            if row["status"] not in EDITION_STATUSES:
                problems.append(f"{where}: 未知 status {row['status']!r}")
            if row["window_scope"] not in SCOPES:
                problems.append(f"{where}: 未知 window_scope {row['window_scope']!r}")
            issued = _day(row["issued_at"], where, problems) if row["issued_at"] else None
            if row["status"] == "issued" and issued is None:
                problems.append(f"{where}: 已发版本缺少发出日期")
            if lo is None or hi is None:
                continue
            audiences = tuple(a for a in row["audiences"].split("|") if a)
            out.append(Edition(row["edition"], lo, hi, row["window_scope"],
                               row["status"], audiences, issued))
        return out

    def _load_announced(self, problems: list[str]) -> list[Announced]:
        out, seen = [], set()
        for row in _read(self.data_dir, "announced_ranks"):
            where = f"announced_ranks[{row['edition']},{row['venue']}]"
            key = (row["edition"], row["venue"])
            if key in seen:
                problems.append(f"{where}: 记录键重复")
            seen.add(key)
            rank = _int(row["rank"], where, problems)
            day = _day(row["as_of"], where, problems)
            if rank is not None and rank < 1:
                problems.append(f"{where}: 名次小于 1")
            if rank is None or day is None:
                continue
            out.append(Announced(row["edition"], row["venue"], rank, day))
        return out

    # ------------------------------------------------------------ cross-check
    def _cross_check(self, problems: list[str]) -> None:
        frames = {f.frame: f for f in self.frames}
        manuals = {m.manual: m for m in self.manuals}
        scans = {s.scan: s for s in self.scans}
        editions = {e.edition for e in self.editions}

        for m in self.manuals:
            if m.frame not in frames:
                problems.append(f"manual_windows[{m.manual}]: 引用不存在的 frame {m.frame!r}")
            elif frames[m.frame].venue != m.venue:
                problems.append(f"manual_windows[{m.manual}]: 馆别与 frame 不一致")

        for s in self.scans:
            if s.frame not in frames:
                problems.append(f"scans[{s.scan}]: 引用不存在的 frame {s.frame!r}")
                continue
            gate = frames[s.frame].gate
            if GATE_TICKET[gate] != s.ticket:
                problems.append(
                    f"scans[{s.scan}]: 票种 {s.ticket} 与门区 {gate} 口径不一致")
            if s.rescan_of and s.rescan_of not in scans:
                problems.append(f"scans[{s.scan}]: 重扫关联 {s.rescan_of!r} 不存在")

        for sp in self.supplements:
            if sp.frame not in frames:
                problems.append(f"supplement[{sp.batch}]: 引用不存在的 frame {sp.frame!r}")
            if sp.manual not in manuals:
                problems.append(f"supplement[{sp.batch}]: 引用不存在的 manual {sp.manual!r}")
            elif manuals[sp.manual].frame != sp.frame:
                problems.append(
                    f"supplement[{sp.batch}]: 凭证与复点不在同一窗 "
                    f"({sp.manual} 属于 {manuals[sp.manual].frame})")

        for a in self.announced:
            if a.edition not in editions:
                problems.append(f"announced_ranks[{a.edition},{a.venue}]: 版本不存在")

    def _collect_notices(self) -> list[str]:
        notices: list[str] = []
        scans = {s.scan: s for s in self.scans}
        cross = [s.scan for s in self.scans
                 if s.rescan_of and s.rescan_of in scans
                 and scans[s.rescan_of].frame != s.frame]
        if cross:
            notices.append(
                f"跨入口重扫 {len(cross)} 笔(均有凭证关联,按首次核销去重): "
                + ", ".join(cross[:5]))
        chains = [s.scan for s in self.scans
                  if s.rescan_of and s.rescan_of in scans and scans[s.rescan_of].rescan_of]
        if chains:
            notices.append(f"重扫链 {len(chains)} 笔,仅保留链首: " + ", ".join(chains[:5]))
        return notices

    # ------------------------------------------------------------------ misc
    def digest(self) -> str:
        """来源文件的内容摘要,用于审计记录。"""
        hasher = hashlib.sha256()
        for path in sorted(self.data_dir.glob("*.csv")):
            hasher.update(path.name.encode())
            hasher.update(path.read_bytes())
        return hasher.hexdigest()[:16]

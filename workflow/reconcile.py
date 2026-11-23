"""按窗核销归属:实到亲子人次、核销(电子)人次、家庭组数三本账的窗级底稿。

口径:
- 重扫去重:已识别的当日同游客重扫(rescan_of 有凭证关联)仅保留首次;
  被剔除的记为重计量。
- 资格未知(family_eligible=unknown)的人次与家庭组数单列,
  不并入已认定亲子人次,也不填成一组。
- 补录按状态归属:confirmed 计入已核证,pending 仅登记不计入。
- 复点按方法归属:random 为独立抽样,incident 跟随故障启动,
  只作佐证,不按同一独立样本理解。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .sources import Frame, Manual, Sources, Supplement


@dataclass
class FrameLedger:
    """单个窗(门区×日×整点)的归属底稿。"""

    frame: Frame
    scan_records: int = 0
    scan_persons_gross: int = 0       # 含重扫的核销人次
    rescan_records: int = 0           # 重扫笔数(重计来源)
    rescan_persons: int = 0           # 重扫人次(重计量)
    scan_persons_net: int = 0         # 去重后核销人次
    scan_persons_eligible: int = 0    # 去重后已认定亲子人次
    scan_persons_unknown: int = 0     # 去重后资格未知人次
    households_eligible: int = 0      # 已认定家庭组数(套票笔数)
    households_unknown: int = 0       # 资格未知家庭组数
    manual: Manual | None = None
    supplement: Supplement | None = None
    in_common_scope: bool = False     # 是否进入联合榜共同范围
    notes: list[str] = field(default_factory=list)

    @property
    def scan_persons(self) -> int:
        """去重后核销人次(电子渠道全量)。"""
        return self.scan_persons_net


def build_ledgers(sources: Sources) -> dict[str, FrameLedger]:
    """为每个窗生成归属底稿。"""
    ledgers = {f.frame: FrameLedger(frame=f) for f in sources.frames}

    for scan in sources.scans:
        ledger = ledgers[scan.frame]
        ledger.scan_records += 1
        ledger.scan_persons_gross += scan.family_size
        if scan.rescan_of:
            # 已识别重扫:仅保留首次,本条计入重计。
            ledger.rescan_records += 1
            ledger.rescan_persons += scan.family_size
            continue
        ledger.scan_persons_net += scan.family_size
        if scan.family_eligible == "yes":
            ledger.scan_persons_eligible += scan.family_size
            if scan.ticket == "bundle":
                ledger.households_eligible += 1
        else:
            ledger.scan_persons_unknown += scan.family_size
            if scan.ticket == "bundle":
                ledger.households_unknown += 1

    for manual in sources.manuals:
        ledger = ledgers[manual.frame]
        if ledger.manual is not None:
            ledger.notes.append(f"同窗多条复点:{ledger.manual.manual} 与 {manual.manual}")
        ledger.manual = manual

    for supplement in sources.supplements:
        ledger = ledgers[supplement.frame]
        if ledger.supplement is not None:
            ledger.notes.append(
                f"同窗多条补录:{ledger.supplement.batch} 与 {supplement.batch}")
        ledger.supplement = supplement

    return ledgers


def common_scope_frames(sources: Sources) -> set[str]:
    """联合榜共同范围:core 口径、统计期内、各馆同日同整点同门区均在营业的窗。

    - closed(未营业)的 (day, hour, gate) 组合对所有馆剔除,保证有效营业时间可比;
    - lost(营业中但记录丢失)保留在范围内,作为待估计组成,不以空白填零;
    - local 口径(group 门区)不进联合榜,可单独公布。
    """
    core = [f for f in sources.frames if f.scope == "core"]
    closed_slots = {(f.day, f.hour, f.gate) for f in core if f.state == "closed"}
    return {f.frame for f in core if (f.day, f.hour, f.gate) not in closed_slots}


def mark_common_scope(ledgers: dict[str, FrameLedger], common: set[str]) -> None:
    for frame_id, ledger in ledgers.items():
        ledger.in_common_scope = frame_id in common

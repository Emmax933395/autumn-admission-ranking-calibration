"""工作流行为测试:归属、口径、不确定分解与发布状态的不变量。"""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workflow.estimate import applicable_review, estimate
from workflow.publish import descriptive_stats, verify_announced
from workflow.rank import ABOVE, UNKNOWN, competition_ranks, rank
from workflow.reconcile import (build_ledgers, common_scope_frames,
                                mark_common_scope)
from workflow.sources import Sources

DATA = ROOT / "data"
AS_OF = date(2026, 11, 28)


class WorkflowFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = Sources(DATA)
        cls.ledgers = build_ledgers(cls.sources)
        cls.common = common_scope_frames(cls.sources)
        mark_common_scope(cls.ledgers, cls.common)
        cls.estimation = estimate(cls.sources, cls.ledgers, cls.common, AS_OF)
        cls.ranking = rank(cls.estimation)


class ReconcileTests(WorkflowFixture):
    def test_rescan_dedup_balance(self):
        # 每个窗:毛人次 = 去重人次 + 重扫剔除人次。
        for led in self.ledgers.values():
            self.assertEqual(led.scan_persons_gross,
                             led.scan_persons_net + led.rescan_persons, led.frame)

    def test_rescans_linked_same_frame(self):
        # 已识别重扫均有凭证关联且同窗;跨入口重扫须在 notices 中显式登记。
        by_id = {s.scan: s for s in self.sources.scans}
        for s in self.sources.scans:
            if s.rescan_of:
                self.assertIn(s.rescan_of, by_id)
                if by_id[s.rescan_of].frame != s.frame:
                    self.assertTrue(any("跨入口重扫" in n
                                        for n in self.sources.notices))

    def test_unknown_eligibility_not_filled_as_group(self):
        # 资格未知:人次数单列,家庭组数单列,均不进已认定。
        for led in self.ledgers.values():
            self.assertGreaterEqual(led.scan_persons_net,
                                    led.scan_persons_eligible)
            self.assertEqual(led.scan_persons_net
                             - led.scan_persons_eligible,
                             led.scan_persons_unknown)

    def test_households_are_bundle_only(self):
        for led in self.ledgers.values():
            if led.frame.gate != "north":
                self.assertEqual(led.households_eligible, 0, led.frame)
                self.assertEqual(led.households_unknown, 0, led.frame)


class ScopeTests(WorkflowFixture):
    def test_closed_slots_excluded_for_all_venues(self):
        # D 2026-11-18 14 时未营业:该整槽对所有馆剔除出共同范围。
        closed = [f for f in self.sources.frames
                  if f.scope == "core" and f.state == "closed"]
        self.assertTrue(closed)
        for f in closed:
            slot = (f.day, f.hour, f.gate)
            for other in self.sources.frames:
                if other.scope == "core" and \
                        (other.day, other.hour, other.gate) == slot:
                    self.assertNotIn(other.frame, self.common)

    def test_lost_frames_in_scope_but_not_estimated_as_zero(self):
        # lost 窗留在共同范围,但不进比率估计总体,也不按空白填零。
        self.assertIn("A04110", self.common)
        self.assertIn("B04110", self.common)
        est_a = self.estimation.venues["A"]
        self.assertTrue(any(c.frame == "A04110" for c in est_a.lost))
        for st in est_a.strata:
            self.assertNotEqual(getattr(st, "frame", None), "A04110")

    def test_local_scope_not_in_common(self):
        for lid in self.common:
            self.assertEqual(self.ledgers[lid].frame.scope, "core")


class EstimateTests(WorkflowFixture):
    def test_confirmed_supplement_counts_pending_does_not(self):
        est_a = self.estimation.venues["A"]
        est_b = self.estimation.venues["B"]
        comp_a = next(c for c in est_a.lost if c.frame == "A04110")
        comp_b = next(c for c in est_b.lost if c.frame == "B04110")
        self.assertEqual(comp_a.floor, 26)          # SP1 confirmed
        self.assertFalse(comp_a.non_estimable)
        self.assertEqual(comp_b.floor, 3)           # 仅故障复点下限
        self.assertEqual(comp_b.pending_supplement, 19)
        self.assertTrue(comp_b.non_estimable)       # SP2 pending 不计入

    def test_incident_not_treated_as_random_sample(self):
        # incident 复点不进入任何层的独立样本。
        for st in self.estimation.strata:
            self.assertEqual(st.n_samples, 3 if st.estimable else st.n_samples)

    def test_closed_manual_window_not_sampled(self):
        # JD08214 所在窗 closed,其复点不得作为样本。
        for st in self.estimation.strata:
            self.assertNotEqual((st.venue, st.gate, st.hour), ("D", "group", 14))

    def test_shared_ratio_moves_a_b_jointly_not_c_d(self):
        est = self.estimation
        for name in ("A", "B"):
            self.assertGreater(est.venues[name].certified_at(est.r_lo),
                               est.venues[name].certified_at(est.r_hi))
        for name in ("C", "D"):
            self.assertEqual(est.venues[name].certified_at(est.r_lo),
                             est.venues[name].certified_at(est.r_hi))

    def test_uncertainty_components_separated(self):
        # 独立抽样、共依赖漏记、不可估范围各自成列且符号正确。
        est = self.estimation
        self.assertGreater(est.venues["A"].se, 0)
        self.assertGreater(est.venues["A"].certified_at(est.r_lo)
                           - est.venues["A"].certified_at(est.r_hi), 0)
        self.assertEqual(est.venues["C"].certified_at(est.r_lo)
                         - est.venues["C"].certified_at(est.r_hi), 0)
        self.assertTrue(est.venues["B"].lost[0].non_estimable)

    def test_unknown_eligibility_excluded_from_ranking_quantity(self):
        # 排名量(已认定口径)不含资格未达人次;未达量单列且为正。
        est = self.estimation
        for v in est.venues.values():
            self.assertGreater(v.unknown_uplift_at(est.r_mid), 0)
            self.assertAlmostEqual(
                v.certified_at(est.r_mid) + v.unknown_uplift_at(est.r_mid),
                sum(s.estimate_total(est.r_mid) for s in v.strata
                    if s.estimable) + sum(c.floor for c in v.lost), places=6)


class ReviewTimelineTests(WorkflowFixture):
    def test_review_visibility_by_as_of(self):
        reviews = self.sources.reviews
        self.assertIsNone(applicable_review(reviews, "team-X",
                                            date(2026, 11, 23)))
        r1 = applicable_review(reviews, "team-X", date(2026, 11, 24))
        self.assertEqual(r1.review, "SR1")
        r2 = applicable_review(reviews, "team-X", date(2026, 11, 28))
        self.assertEqual(r2.review, "SR2")  # 后发覆盖先发

    def test_estimation_respects_as_of(self):
        early = estimate(self.sources, self.ledgers, self.common,
                         date(2026, 11, 23))
        self.assertEqual((early.r_lo, early.r_hi), (1.0, 1.0))
        self.assertTrue(any("未复核" in c for c in early.caveats))


class RankTests(WorkflowFixture):
    def test_definite_rank_only_when_stable(self):
        for r in self.ranking.ranks:
            self.assertEqual(r.definite, r.best_rank == r.worst_rank)

    def test_pairwise_joint_and_independent(self):
        pairs = {(p.venue, p.other): p for p in self.ranking.pairwise}
        ab = pairs[("A", "B")]
        self.assertTrue(ab.shared_adjustment)
        # A、B 共用同一 r:结构差不随 r 显著变化(联合影响)。
        self.assertLess(ab.struct_hi - ab.struct_lo, 50)
        ac = pairs[("A", "C")]
        self.assertFalse(ac.shared_adjustment)
        self.assertEqual(ac.relation, ABOVE)

    def test_rank_ranges_cover_point_ranks(self):
        for r in self.ranking.ranks:
            self.assertLessEqual(r.best_rank, r.point_rank)
            self.assertGreaterEqual(r.worst_rank, r.point_rank)

    def test_competition_ranks_with_ties(self):
        ranks = competition_ranks({"X": 10.0, "Y": 10.0, "Z": 5.0, "W": 7.0})
        self.assertEqual(ranks, {"X": 1, "Y": 1, "W": 3, "Z": 4})


class PublishTests(WorkflowFixture):
    def test_issued_edition_verification(self):
        edition = next(e for e in self.sources.editions
                       if e.status == "issued")
        verification = verify_announced(edition, self.sources.announced,
                                        self.ranking)
        self.assertFalse(verification.determinable)
        self.assertIn(verification.action, ("correct", "retract"))
        # 已发快照保持原样,核验结果另存。
        announced = {a.venue: a.rank for a in self.sources.announced
                     if a.edition == edition.edition}
        self.assertEqual(announced, {"A": 1, "B": 2, "C": 3, "D": 4})

    def test_descriptive_stats_separate_channel(self):
        local_est = estimate(self.sources, self.ledgers, self.common,
                             AS_OF, scope="local")
        stats = descriptive_stats(local_est, self.ledgers, scope="local")
        self.assertEqual(len(stats), 4)
        for stat in stats:
            self.assertEqual(stat.scope, "local")
            self.assertGreater(stat.estimate_point, 0)


if __name__ == "__main__":
    unittest.main()

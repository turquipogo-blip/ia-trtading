import unittest
from octodesk_strategy import entry_filter, score_candidate, update_pullback_retest


class PullbackRetestStrategyTests(unittest.TestCase):
    def setUp(self):
        self.token={"mint":"TOKEN","price_usd":1.0,"pair_age_hours":2.0,
          "change_5m":2.0,"change_1h":8.0,"buys_5m":30,"sells_5m":12,
          "buy_ratio_5m":0.71,"buy_ratio_1h":0.64,"vol_accel":2.2,
          "volume_5m":50000,"volume_1h":300000,"volume_24h":1000000,
          "liquidity_usd":150000,"fdv":5000000,"fdv_liq_ratio":8.0}
        self.cfg={"min_pair_age_minutes":30,"min_change_5m":0.5,"max_change_5m":8,
          "min_change_1h":1,"max_change_1h":40,"min_buys_5m":12,
          "min_buy_ratio_5m":0.62,"min_vol_accel":1.5,"min_volume_m5_usd":10000,
          "min_liquidity_usd":50000,"min_volume_h24_usd":100000,
          "max_fdv_usd":30000000,"max_fdv_liq_ratio":20,"pullback_min_pct":0.6,
          "pullback_max_pct":2.8,"pullback_rebound_pct":0.6,
          "pullback_max_chase_pct":0.3,"confirm_ticks_required":3,"setup_ttl_sec":180}

    def test_quality_gate_accepts_good_setup(self):
        self.assertTrue(entry_filter(self.token,self.cfg)[0])

    def test_unknown_pair_age_fails_closed(self):
        self.assertFalse(entry_filter(dict(self.token,pair_age_hours=None),self.cfg)[0])

    def test_overextended_move_rejected(self):
        self.assertFalse(entry_filter(dict(self.token,change_5m=12),self.cfg)[0])

    def test_score_is_deterministic(self):
        self.assertEqual(score_candidate(self.token),score_candidate(self.token))

    def test_pullback_then_three_rebound_snapshots(self):
        state={}
        sequence=[(100.0,0),(101.0,1),(100.2,2),(100.5,3),(100.9,4),(100.95,5),(101.0,6)]
        results=[update_pullback_retest(state,dict(self.token,price_usd=p),float(t),self.cfg) for p,t in sequence]
        self.assertIn("pullback",results[2][2])
        self.assertFalse(results[4][0])
        self.assertFalse(results[5][0])
        self.assertTrue(results[6][0])

    def test_deep_pullback_resets(self):
        state={}
        update_pullback_retest(state,dict(self.token,price_usd=100),0.0,self.cfg)
        update_pullback_retest(state,dict(self.token,price_usd=101),1.0,self.cfg)
        result=update_pullback_retest(state,dict(self.token,price_usd=97),2.0,self.cfg)
        self.assertIn("too deep",result[2])

    def test_bounce_without_reclaim_does_not_confirm(self):
        state={}
        update_pullback_retest(state,dict(self.token,price_usd=101),0.0,self.cfg)
        update_pullback_retest(state,dict(self.token,price_usd=98.3),1.0,self.cfg)
        result=update_pullback_retest(state,dict(self.token,price_usd=99.0),2.0,self.cfg)
        self.assertFalse(result[0])
        self.assertEqual(result[1],0)


if __name__=="__main__":
    unittest.main()

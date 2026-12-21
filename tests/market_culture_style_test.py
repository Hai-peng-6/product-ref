"""Offline tests for Priority Group 08 (Modules 09, 10, 12, 13):
- 09-1 / 09-2: missing scores NEVER default to 70 (unranked / 待核);
  "茶文化书签" NOT misclassified as food; real tea/pastry/ice-cream IS flagged;
  evidence source classification (现场证据/行业参考/推断)
- 10-1 / 10-2: versioned BOM cost breakdown, missing price NEVER treated as 0,
  zero-qty blocked, non-positive contribution cannot break even,
  multi-batch [100, 500, 1000, 3000, 5000] & reorder without double-amortizing one-time fees
- 12-1 / 12-2: cultural source verification, creative hypothesis blocked from factual copy,
  building real-photo + inscription direction check, source conflict surfaced
- 13-1 / 13-2: style control (原创/参考延展/工程还原), series color-swap without changing IP,
  rejected elements never flow back, single-SKU edit does not pollute other SKUs,
  unselected proposals remain candidate only
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DESIGN_SCRIPTS = ROOT / 'plugins/product-ref/skills/wenchuang-design/scripts'
MARKET_SCRIPT = ROOT / 'plugins/product-ref/skills/wenchuang-market/scripts/market_eval.py'
MARKET_SAMPLE = ROOT / 'plugins/product-ref/skills/wenchuang-market/references/选品评估示例.json'

sys.path.insert(0, str(DESIGN_SCRIPTS))


def _load_market_eval():
    spec = importlib.util.spec_from_file_location('ws08_market_eval', MARKET_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MarketAndCostTest(unittest.TestCase):
    def test_09_2_tea_culture_bookmark_not_misclassified_as_food(self):
        me = _load_market_eval()

        # "茶文化书签" is stationery/bookmark themed on tea culture — NOT food!
        risks_bm = me.detect_risks('茶文化书签', category='金属书签', notes='黄铜镂空茶芽纹样，研学纪念品')
        self.assertFalse(any('食品' in r for r in risks_bm), f'茶文化书签不应误判为食品：{risks_bm}')

        # Real tea / food products MUST still trigger food compliance review
        for name, cat, note in [
            ('武当青砖茶礼盒', '茶叶茶礼', '内含200g紧压青砖茶'),
            ('净乐宫国风糕点', '文创糕点', '烘焙绿豆糕礼盒'),
            ('南水北调文创雪糕', '文创冷饮', '景区打卡冰糕'),
            ('联名矿泉水', '饮用水', '定制瓶盖水'),
        ]:
            risks = me.detect_risks(name, category=cat, notes=note)
            self.assertTrue(any('食品' in r for r in risks), f'{name} 应触发食品合规复核：{risks}')

    def test_09_2_missing_scores_never_default_to_70_and_unranked(self):
        me = _load_market_eval()

        sample = {
            'project': '缺项评估反例测试',
            'role': '景区IP方',
            'items': [
                {
                    'name': '完整五维滑轨冰箱贴',
                    'category': '冰箱贴',
                    'scores': {'market': 92, 'social': 90, 'moat': 88, 'economics': 85, 'feasibility': 86},
                    'evidence': [{'type': '现场证据', 'source': '小红书2026-12检索', 'date': '2026-12-13'}],
                },
                {
                    'name': '缺三项维度的新品',
                    'category': '摆件',
                    'scores': {'market': 80, 'social': 75},
                },
                {
                    'name': '含空值维度的茶文化书签',
                    'category': '书签',
                    'scores': {'market': 85, 'social': 80, 'moat': None, 'economics': 78, 'feasibility': 82},
                },
            ],
        }
        res = me.evaluate_catalog(sample)
        self.assertEqual(len(res['ranked_items']), 1)
        self.assertEqual(res['ranked_items'][0]['name'], '完整五维滑轨冰箱贴')
        self.assertEqual(len(res['unranked_items']), 2)
        for u in res['unranked_items']:
            self.assertEqual(u['tier'], '待核')
            self.assertIsNone(u['total'])
            self.assertTrue(len(u['missing_dimensions']) >= 1)

        # Verify built-in sample still ranks cleanly via CLI/function
        if MARKET_SAMPLE.is_file():
            orig_data = json.loads(MARKET_SAMPLE.read_text('utf-8-sig'))
            orig_res = me.evaluate_catalog(orig_data)
            self.assertTrue(len(orig_res['ranked_items']) >= 1)

        # CLI smoke check (catches Python 3.14 argparse % escape bug)
        import subprocess
        r_cli = subprocess.run(
            [sys.executable, '-I', '-B', '-X', 'utf8', str(MARKET_SCRIPT), 'benchmark', '--query', '冰箱贴', '--json'],
            capture_output=True, text=True, encoding='utf-8', check=True,
        )
        self.assertIn('冰箱贴', r_cli.stdout)

    def test_10_1_and_10_2_bom_missing_price_zero_qty_and_multi_batch_reorder(self):
        me = _load_market_eval()

        # Missing price must NOT be treated as 0
        with self.assertRaisesRegex(ValueError, '缺价|缺失|不得按 0'):
            me.calculate_bom_profit(
                bom=[
                    {'item': '黄铜主体', 'category': '材料', 'unit_cost': 8.0, 'source_type': '实报', 'currency': 'CNY'},
                    {'item': '定制礼盒', 'category': '包装', 'unit_cost': None, 'source_type': '待补', 'currency': 'CNY'},
                ],
                retail_price=68.0,
                production_qty=500,
                effective_sales_qty=450,
                one_time_fees=[{'item': '开模费', 'amount': 2000.0}],
            )

        # Zero production or sales qty rejected
        with self.assertRaisesRegex(ValueError, '数量|大于 0'):
            me.calculate_bom_profit(
                bom=[{'item': '主体', 'category': '材料', 'unit_cost': 10.0, 'source_type': '实报'}],
                retail_price=50.0,
                production_qty=0,
                effective_sales_qty=0,
            )

        # Non-positive unit contribution explicitly states cannot break even
        loss = me.calculate_bom_profit(
            bom=[
                {'item': '主体', 'category': '材料', 'unit_cost': 25.0, 'source_type': '实报'},
                {'item': '配件', 'category': '配件', 'unit_cost': 8.0, 'source_type': '实报'},
                {'item': '包装', 'category': '包装', 'unit_cost': 5.0, 'source_type': '估算'},
            ],
            retail_price=40.0,
            production_qty=500,
            effective_sales_qty=450,
            channel_rate=0.30,
            shipping=5.0,
            return_rate=0.10,
            one_time_fees=[{'item': '开模', 'amount': 3000.0}],
        )
        self.assertLessEqual(loss['metrics']['contribution_margin_per_unit'], 0)
        self.assertIsNone(loss['metrics']['breakeven_units'])
        self.assertIn('无法按此条件回本', loss['verdict'])

        # Multi-batch comparison [100, 500, 1000, 3000, 5000] + reorder does NOT double-amortize mold fee
        bom_ok = [
            {'item': '主体工艺', 'category': '加工', 'unit_cost': 10.0, 'source_type': '实报'},
            {'item': '包装礼盒', 'category': '包装', 'unit_cost': 4.0, 'source_type': '估算'},
            {'item': '质检损耗', 'category': '质检损耗', 'unit_cost': 1.0, 'source_type': '估算'},
        ]
        batches = me.compare_batches(
            bom=bom_ok,
            retail_price=78.0,
            batches=[100, 500, 1000, 3000, 5000],
            one_time_fees=[{'item': '开模费', 'amount': 4000.0, 'recoverable_on_first_batch': True}],
            sell_through_rate=0.90,
            channel_rate=0.25,
            shipping=5.0,
            return_rate=0.10,
            tier_discounts={1000: 0.92, 3000: 0.85},
        )
        self.assertEqual([b['production_qty'] for b in batches['first_batch']], [100, 500, 1000, 3000, 5000])
        self.assertEqual(batches['first_batch'][0]['unsold_inventory'], 10)
        # Reorder must NOT charge the 4000 mold fee again
        self.assertEqual(batches['reorder_batch'][0]['one_time_amortized_total'], 0.0)
        self.assertGreater(batches['reorder_batch'][1]['net_profit_per_effective_unit'], batches['first_batch'][1]['net_profit_per_effective_unit'])

        # All 18 built-in benchmarks must match assign_tier(score)
        for row in me.BENCHMARKS:
            expected_tier, _ = me.assign_tier(row['score'])
            self.assertEqual(row['tier'], expected_tier, f"Benchmark {row['id']} score={row['score']} tier mismatch")

        # CLI `bom --compare` round-trip check
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            bom_in = Path(td) / 'bom_in.json'
            bom_out = Path(td) / 'bom_out.json'
            bom_in.write_text(json.dumps({
                'bom': bom_ok,
                'retail_price': 78.0,
                'batches': [100, 500, 1000],
                'one_time_fees': [{'item': '开模费', 'amount': 4000.0, 'recoverable_on_first_batch': True}],
                'tier_discounts': {'1000': 0.92},
            }, ensure_ascii=False), 'utf-8')
            r_bom = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(MARKET_SCRIPT), 'bom', '--input', str(bom_in), '--compare', '--out', str(bom_out)],
                capture_output=True, text=True, encoding='utf-8', check=True,
            )
            self.assertTrue(bom_out.is_file(), r_bom.stdout + r_bom.stderr)
            bom_rep = json.loads(bom_out.read_text('utf-8'))
            self.assertEqual([b['production_qty'] for b in bom_rep['first_batch']], [100, 500, 1000])
            self.assertEqual(bom_rep['reorder_batch'][0]['one_time_amortized_total'], 0.0)


class CultureAndStyleControlTest(unittest.TestCase):
    def test_12_culture_source_verification_and_hypothesis_guard(self):
        import culture_style as cs

        # Creative hypothesis used in formal factual copy OR building missing real photo/inscription check must fail
        bad = cs.audit_culture_elements([
            {
                'name': '净乐宫山门题字',
                'category': '建筑',
                'fact_level': '已核事实',
                'source': {'ref': '实景照_01.jpg', 'date': '2026-12-13'},
                'has_real_building_photo': False,
                'inscription_direction_checked': False,
                'used_in_formal_copy_as_fact': True,
            },
            {
                'name': '传说中的龙泉玉佩',
                'category': '历史',
                'fact_level': '创意假设',
                'source': {},
                'used_in_formal_copy_as_fact': True,
            },
            {
                'name': '地标建成年份',
                'category': '历史',
                'fact_level': '已核事实',
                'source': {'ref': '县志A vs 百科B', 'date': '2026-12-13'},
                'source_conflict': True,
            },
        ])
        self.assertFalse(bad['ok'])
        self.assertTrue(any('实景' in e for e in bad['errors']))
        self.assertTrue(any('题字方向' in e for e in bad['errors']))
        self.assertTrue(any('创意假设' in e for e in bad['errors']))
        self.assertTrue(any('来源冲突' in e for e in bad['errors']))

        # Verified element passes cleanly
        good = cs.audit_culture_elements([
            {
                'name': '净乐宫红墙琉璃瓦',
                'category': '建筑',
                'fact_level': '已核事实',
                'source': {'ref': 'LIB-004 第2页实景图', 'date': '2026-12-13'},
                'has_real_building_photo': True,
                'inscription_direction_checked': True,
                'retain': '屋脊与层数比例',
                'allow_change': '简化次要暗纹',
                'restrictions': '不得删改题字顺序',
                'used_in_formal_copy_as_fact': True,
            }
        ])
        self.assertTrue(good['ok'], good)

    def test_13_style_lock_series_isolation_and_rejected_element_guard(self):
        import culture_style as cs

        # 1. Engineering restoration must lock original SKU (no redesign); unselected proposal stays candidate
        eng_bad = cs.audit_style_control(
            mode='工程还原',
            locked_sku_changed=True,
            palette=['#173955', '#F2E7CF'],
            forbidden_elements=['仿纸币角码', '赛博霓虹'],
            proposals=[
                {'id': 'A', 'elements': ['青莲纹', '赛博霓虹'], 'status': '已锁定'},
            ],
            user_selected_id=None,
        )
        self.assertFalse(eng_bad['ok'])
        self.assertTrue(any('工程还原' in e for e in eng_bad['errors']))
        self.assertTrue(any('赛博霓虹' in e for e in eng_bad['errors']))
        self.assertTrue(any('候选' in e for e in eng_bad['errors']))

        # 2. Series isolation: color swap must NOT alter IP proportion; editing SKU-B must NOT pollute SKU-A/C
        before_series = {
            'SKU-A': {'ip_proportion': '1:1.6', 'color': '青莲蓝', 'outline_hash': 'AAA'},
            'SKU-B': {'ip_proportion': '1:1.6', 'color': '朱砂红', 'outline_hash': 'BBB'},
            'SKU-C': {'ip_proportion': '1:1.6', 'color': '鎏金黄', 'outline_hash': 'CCC'},
        }
        # Bad edit: edited SKU-B but changed IP proportion AND accidentally polluted SKU-A
        after_bad = {
            'SKU-A': {'ip_proportion': '1:1.6', 'color': '被串改色', 'outline_hash': 'AAA'},
            'SKU-B': {'ip_proportion': '1:2.1', 'color': '松烟青', 'outline_hash': 'BBB'},
            'SKU-C': {'ip_proportion': '1:1.6', 'color': '鎏金黄', 'outline_hash': 'CCC'},
        }
        iso_bad = cs.verify_series_isolation(before_series, after_bad, edited_skus=['SKU-B'])
        self.assertFalse(iso_bad['ok'])
        self.assertTrue(any('IP' in e for e in iso_bad['errors']))
        self.assertTrue(any('SKU-A' in e for e in iso_bad['errors']))

        # Good edit: only SKU-B color changed, IP proportion intact, SKU-A & SKU-C untouched
        after_good = {
            'SKU-A': {'ip_proportion': '1:1.6', 'color': '青莲蓝', 'outline_hash': 'AAA'},
            'SKU-B': {'ip_proportion': '1:1.6', 'color': '松烟青', 'outline_hash': 'BBB'},
            'SKU-C': {'ip_proportion': '1:1.6', 'color': '鎏金黄', 'outline_hash': 'CCC'},
        }
        iso_good = cs.verify_series_isolation(before_series, after_good, edited_skus=['SKU-B'])
        self.assertTrue(iso_good['ok'], iso_good)


if __name__ == '__main__':
    unittest.main(verbosity=2)

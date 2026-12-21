"""The two extra exits added on top of the base delivery model:
   T2 multi-size acceptance (spread + page) and T4 工艺分层 proof mode."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SD = Path(__file__).resolve().parents[1] / 'plugins/product-ref/skills/wenchuang-design/scripts'
sys.path.insert(0, str(SD))
import check_flow
import production


def params(size=(140, 210), bleed='3 mm', split=''):
    return {
        '尺寸': {'值': list(size), '状态': '设计建议', '依据': 'x'},
        '出血': {'值': bleed, '状态': '资料约束', '依据': 'x'},
        '分件尺寸': {'值': split, '状态': '设计建议', '依据': 'x'},
    }


class MultiSizeCases(unittest.TestCase):
    def test_single_size_unchanged(self):
        sizes = check_flow._expected_pdf_sizes(params())
        self.assertEqual(sizes, [(140.0, 210.0, 3.0)])

    def test_spread_declared_adds_a_second_size(self):
        sizes = check_flow._expected_pdf_sizes(params(split='封面展开 280 × 210；内页 140 × 210'))
        self.assertIn((140.0, 210.0, 3.0), sizes)
        self.assertIn((280.0, 210.0, 3.0), sizes)
        self.assertEqual(len(sizes), 2)

    def test_duplicate_declaration_deduped(self):
        sizes = check_flow._expected_pdf_sizes(params(split='140 x 210；280 × 210；180*220'))
        self.assertEqual(len(sizes), 3)

    def test_no_size_param_still_parses_parts(self):
        p = params(split='封面 286 x 216')
        p['尺寸'] = {'值': '', '状态': '待确认', '依据': ''}
        sizes = check_flow._expected_pdf_sizes(p)
        self.assertEqual([(286.0, 216.0, 3.0)], sizes)

    def test_size_options_normalises_both_shapes(self):
        self.assertEqual(check_flow._size_options((1, 2, 3)), [(1, 2, 3)])
        self.assertEqual(check_flow._size_options([(1, 2, 3), (4, 5, 6)]), [(1, 2, 3), (4, 5, 6)])
        self.assertEqual(check_flow._size_options(None), [])


class ProofModeCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, payload):
        (self.dir / '核验.json').write_text(json.dumps(payload, ensure_ascii=False), 'utf8')

    def test_default_is_part_split(self):
        self.write({'方案': 'A'})
        self.assertEqual(production.proof_mode(self.dir), '零件拆分')

    def test_layer_mode_recognised(self):
        self.write({'核验模式': '工艺分层'})
        self.assertEqual(production.proof_mode(self.dir), '工艺分层')

    def test_unknown_mode_falls_back(self):
        self.write({'核验模式': '随便写的'})
        self.assertEqual(production.proof_mode(self.dir), '零件拆分')

    def test_missing_file_falls_back(self):
        self.assertEqual(production.proof_mode(self.dir), '零件拆分')

    def test_layer_proof_requires_two_layers(self):
        self.write({
            '核验模式': '工艺分层', '项目摘要': 'x', '方案': 'B', '原图': 'nope.jpg',
            '工艺层': [{'图层': 'CUT_刀线', '作用': '模切', '规格': '0.6 mm'}],
            '分层文件': {'PSD': 'a.psd', '保存时间': '2026-12-13T03:00:00+08:00'},
            '复核': {}, '文件SHA256': {},
        })
        with self.assertRaisesRegex(ValueError, '工艺层至少两项|请使用核验目录内的原图'):
            production.verify_layer_proof(self.dir, {'项目摘要': 'x', '方案': 'B'},
                                          {'交付根目录': str(self.dir / 'deliver'), '文件SHA256': {}})


if __name__ == '__main__':
    unittest.main()

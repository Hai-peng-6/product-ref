"""Priority 02 standalone geometry, vectorization, AI multi-page and CDR reopen tests.

Covers 17-1, 17-2, 17-3, 04-3, 05-3 offline rules and counterexamples without launching AI/CDR.
"""
import math
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
import check_flow
import geometry


def _write_dxf(path, entities_text):
    body = (
        '0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n'
        '0\nSECTION\n2\nENTITIES\n'
        + entities_text +
        '0\nENDSEC\n0\nEOF\n'
    )
    path.write_text(body, encoding='ascii')
    return path


def _make_multipage_pdf(path, pages):
    """Build a multi-page CMYK PDF where each page has (w_mm, h_mm, bleed_mm)."""
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, FloatObject, NameObject

    pt = 72.0 / 25.4
    writer = PdfWriter()
    for w_mm, h_mm, bleed_mm in pages:
        mw, mh = (w_mm + 2 * bleed_mm) * pt, (h_mm + 2 * bleed_mm) * pt
        tx0, ty0 = bleed_mm * pt, bleed_mm * pt
        page = writer.add_blank_page(width=mw, height=mh)
        page[NameObject('/BleedBox')] = ArrayObject([FloatObject(0), FloatObject(0), FloatObject(mw), FloatObject(mh)])
        page[NameObject('/TrimBox')] = ArrayObject([FloatObject(tx0), FloatObject(ty0), FloatObject(tx0 + w_mm * pt), FloatObject(ty0 + h_mm * pt)])
        stream = DecodedStreamObject()
        stream.set_data(b'0 0 0 1 k 10 10 20 20 re f')
        page[NameObject('/Contents')] = writer._add_object(stream)
    with open(path, 'wb') as f:
        writer.write(f)
    return path


class GeometryVectorCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _svg(self, name, body, w=100, h=150):
        p = self.root / name
        p.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">'
            + body + '</svg>',
            encoding='utf8',
        )
        return p

    def test_svg_arc_slot_reversed_dedup_and_skew_transforms(self):
        # Capsule / stadium arc slot using SVG 2 A command (including compact flags `01`)
        arc_slot = 'M 20 30 L 60 30 A 5 5 0 0160 40 L 20 40 A 5 5 0 0 1 20 30 Z'
        rev_slot = 'M 20 30 A 5 5 0 0 0 20 40 L 60 40 A 5 5 0 0060 30 L 20 30 Z'
        p = self._svg('arc_ok.svg', f'<g id="CUT"><rect width="90" height="90"/><path d="{arc_slot}"/></g>')
        self.assertEqual(check_flow.inspect_svg(p)['状态'], '通过')

        # Reversed duplicate arc slot in same group -> caught, then safely cleaned in copy
        p_dup = self._svg('arc_dup.svg', f'<g id="CUT"><rect width="90" height="90"/><path d="{arc_slot}"/><path d="{rev_slot}"/></g>')
        self.assertEqual(check_flow.inspect_svg(p_dup)['状态'], '不通过')
        cleaned = self.root / 'arc_clean.svg'
        self.assertEqual(geometry.clean_cuts(p_dup, cleaned), 1)
        self.assertEqual(check_flow.inspect_svg(cleaned)['状态'], '通过')

        # Compound affine transforms including skewX / skewY
        p_skew = self._svg('skew.svg', '<g id="CUT" transform="translate(20 20) skewX(10) skewY(-5)"><rect width="30" height="20"/></g>')
        self.assertEqual(check_flow.inspect_svg(p_skew)['状态'], '通过')

        # Singular transform and unsupported path command must fail
        for label, bad_body in (
            ('singular_scale', '<g id="CUT" transform="scale(0 1)"><rect width="20" height="20"/></g>'),
            ('invalid_cmd', '<g id="CUT"><path d="M 10 10 B 20 20 Z"/></g>'),
        ):
            with self.subTest(case=label):
                pb = self._svg(f'{label}.svg', bad_body)
                self.assertEqual(check_flow.inspect_svg(pb)['状态'], '不通过')

    def test_legal_shared_edges_open_fold_cross_layer_hollows_and_fragments(self):
        # Legal: adjacent fills sharing edge, fill+stroke, open FOLD crease, SCREEN_TICKS, cross-layer CUT/CUT_BACK hollows
        body = (
            '<g id="ART">'
            '<rect x="10" y="10" width="30" height="30" fill="#aa0000" stroke="none"/>'
            '<rect x="40" y="10" width="30" height="30" fill="#0000aa" stroke="none"/>'
            '<rect x="10" y="10" width="30" height="30" fill="none" stroke="#000000"/>'
            '</g>'
            '<g id="FOLD"><line x1="10" y1="60" x2="80" y2="60" stroke="blue"/></g>'
            '<g id="SCREEN_TICKS"><line x1="10" y1="80" x2="10" y2="85"/><line x1="11" y1="80" x2="11" y2="85"/></g>'
            '<g id="CUT"><rect x="5" y="5" width="80" height="100"/><circle cx="30" cy="30" r="5"/></g>'
            '<g id="CUT_BACK"><rect x="5" y="5" width="80" height="100"/><circle cx="30" cy="30" r="5"/></g>'
        )
        p_ok = self._svg('legal.svg', body)
        self.assertEqual(check_flow.inspect_svg(p_ok)['状态'], '通过')
        rep_ok = geometry.inspect_geometry(ET.parse(p_ok).getroot())
        self.assertEqual(rep_ok['状态'], '通过')
        self.assertIn('FOLD', rep_ok['工艺层'])

        # Counterexample 1: Micro-fragment (< 0.25 mm closed cut contour) -> flagged with structured location
        p_frag = self._svg('frag.svg', '<g id="CUT"><rect x="10" y="10" width="50" height="50"/><rect id="tiny_bit" x="20" y="20" width="0.04" height="0.04"/></g>')
        rep_frag = geometry.inspect_geometry(ET.parse(p_frag).getroot())
        self.assertEqual(rep_frag['状态'], '不通过')
        self.assertTrue(any('碎段' in x for x in rep_frag['冲突项']))
        self.assertTrue(any(r['类型'] == '碎段' and r['对象'] == 'tiny_bit' for r in rep_frag['定位明细']))

        # Counterexample 2: Isolated single node / zero-length path
        p_iso = self._svg('iso.svg', '<g id="CUT"><path d="M 10 10 L 10 10 Z"/></g>')
        self.assertEqual(check_flow.inspect_svg(p_iso)['状态'], '不通过')

    def test_dxf_arc_bulge_and_shape_equivalence_across_segment_counts(self):
        # 1. Same rectangle with subdivided collinear edges in DXF -> MUST PASS (17-3)
        svg_rect = self._svg('rect.svg', '<g id="CUT"><rect x="10" y="20" width="80" height="50"/></g>', w=100, h=100)
        # Flipped Y: y=20..70 becomes y=30..80
        dxf_subdiv = _write_dxf(self.root / 'rect_subdiv.dxf', (
            '0\nLWPOLYLINE\n8\nCUT\n90\n6\n70\n1\n'
            '10\n10\n20\n30\n'
            '10\n50\n20\n30\n'
            '10\n90\n20\n30\n'
            '10\n90\n20\n80\n'
            '10\n40\n20\n80\n'
            '10\n10\n20\n80\n'
        ))
        self.assertFalse(geometry.mismatch(svg_rect, dxf_subdiv))

        # 2. Curved arc slot (SVG `A` vs DXF LWPOLYLINE bulge=1.0 semicircle ends) -> MUST PASS (17-3)
        # Slot in SVG (w=100, h=100): y=40..50 -> flipped y=50..60, semicircles centered at (20,55) and (60,55) r=5
        svg_slot = self._svg(
            'slot.svg',
            '<g id="CUT">'
            '<rect x="5" y="5" width="90" height="90"/>'
            '<path d="M 20 40 L 60 40 A 5 5 0 0 1 60 50 L 20 50 A 5 5 0 0 1 20 40 Z"/>'
            '<circle cx="80" cy="20" r="4"/>'
            '</g>',
            w=100, h=100,
        )
        # In DXF (Y up): outer rect (5,5)-(95,95); slot bottom y=50 -> (60,50) bulge=1 -> (60,60) -> (20,60) bulge=1 -> (20,50); hole at (80,80) r=4
        rect_ent = '0\nLWPOLYLINE\n8\nCUT\n90\n4\n70\n1\n10\n5\n20\n5\n10\n95\n20\n5\n10\n95\n20\n95\n10\n5\n20\n95\n'
        bulge_slot = (
            '0\nLWPOLYLINE\n8\nCUT\n90\n4\n70\n1\n'
            '10\n20\n20\n50\n'
            '10\n60\n20\n50\n42\n1.0\n'
            '10\n60\n20\n60\n'
            '10\n20\n20\n60\n42\n1.0\n'
        )
        hole_ent = '0\nCIRCLE\n8\nCUT\n10\n80\n20\n80\n40\n4\n'
        dxf_bulge = _write_dxf(self.root / 'slot_bulge.dxf', rect_ent + bulge_slot + hole_ent)
        self.assertFalse(geometry.mismatch(svg_slot, dxf_bulge))

        # 3. Same arc slot using DXF LINE + ARC entities -> MUST PASS
        arc_ents = (
            '0\nLINE\n8\nCUT\n10\n20\n20\n50\n11\n60\n21\n50\n'
            '0\nARC\n8\nCUT\n10\n60\n20\n55\n40\n5\n50\n270\n51\n90\n'
            '0\nLINE\n8\nCUT\n10\n60\n20\n60\n11\n20\n21\n60\n'
            '0\nARC\n8\nCUT\n10\n20\n20\n55\n40\n5\n50\n90\n51\n270\n'
        )
        dxf_arc = _write_dxf(self.root / 'slot_arc.dxf', rect_ent + arc_ents + hole_ent)
        self.assertFalse(geometry.mismatch(svg_slot, dxf_arc))

        # 4. Counterexamples (17-3): 弯槽变直槽, 孔位丢失, 孔位偏移, 镜像错误, 重复切割
        flat_slot = (
            '0\nLWPOLYLINE\n8\nCUT\n90\n4\n70\n1\n'
            '10\n20\n20\n50\n10\n60\n20\n50\n10\n60\n20\n60\n10\n20\n20\n60\n'
        )
        shifted_hole = '0\nCIRCLE\n8\nCUT\n10\n80.5\n20\n80\n40\n4\n'
        mirrored_hole = '0\nCIRCLE\n8\nCUT\n10\n20\n20\n80\n40\n4\n'
        for label, ents in (
            ('curved_slot_flattened', rect_ent + flat_slot + hole_ent),
            ('missing_hole', rect_ent + bulge_slot),
            ('shifted_hole', rect_ent + bulge_slot + shifted_hole),
            ('mirrored_hole', rect_ent + bulge_slot + mirrored_hole),
            ('duplicate_cut', rect_ent + rect_ent + bulge_slot + hole_ent),
        ):
            with self.subTest(case=label):
                bad_dxf = _write_dxf(self.root / f'{label}.dxf', ents)
                self.assertTrue(geometry.mismatch(svg_slot, bad_dxf), label)

    def test_vectorization_comparison_and_pattern_svg_17_1(self):
        # Pattern SVG: pure vector passes; embedded bitmap fails; frame-only fails for D13 but passes for 纯刀版
        p_ok = self._svg('pat_ok.svg', '<g id="CUT"><rect width="80" height="80"/></g><g id="ART"><circle cx="40" cy="40" r="15" fill="#cc2222"/></g>')
        self.assertEqual(geometry.inspect_pattern_svg(p_ok, require_pattern=True)['状态'], '通过')

        p_embed = self._svg('pat_embed.svg', '<g id="CUT"><rect width="80" height="80"/></g><g id="ART"><image x="5" y="5" width="70" height="70" href="fake.png"/></g>')
        self.assertEqual(geometry.inspect_pattern_svg(p_embed, require_pattern=True)['状态'], '不通过')
        self.assertEqual(check_flow.inspect_svg(p_embed)['状态'], '不通过')

        p_frame_only = self._svg('frame_only.svg', '<g id="CUT"><rect width="80" height="80"/></g>')
        self.assertEqual(geometry.inspect_pattern_svg(p_frame_only, require_pattern=True)['状态'], '不通过')
        self.assertEqual(geometry.inspect_pattern_svg(p_frame_only, require_pattern=False)['状态'], '通过')

        # 17-1 vectorization record comparison
        sha_flat = 'a' * 64
        sha_orig = 'b' * 64
        valid_vec = {
            '输入': {'来源类型': '03高清平面分件', '输入SHA256': sha_flat, '原始效果图SHA256': sha_orig, '带透视或实物场景': False},
            '同图对比候选': [
                {'方法': 'Illustrator图像描摹', '参数': '6色高精度', '输入SHA256': sha_flat, '是否在线服务': False, '满足工艺与可编辑要求': True, '入选': True, '选择理由': '镂空与细线完整，节点数适中'},
                {'方法': 'PowerTRACE轮廓描摹', '参数': '细节85平滑20', '输入SHA256': sha_flat, '是否在线服务': False, '满足工艺与可编辑要求': True, '入选': False, '选择理由': ''},
            ],
            '验收': {'要求纯矢量': True, '隐藏参考位图后纹样完整': True, '独立选中与试改色通过': True, '仅有外框无内部纹样': False, '含嵌入位图冒充纯矢量': False},
        }
        self.assertEqual(geometry.verify_vectorization_record(valid_vec)['状态'], '通过')

        import copy
        for label, mut in (
            ('perspective_photo', lambda r: r['输入'].update(带透视或实物场景=True)),
            ('raw_orig_image', lambda r: r['输入'].update(输入SHA256=sha_orig)),
            ('only_one_candidate', lambda r: r.update(同图对比候选=[r['同图对比候选'][0]])),
            ('different_input_sha_cand', lambda r: r['同图对比候选'][1].update(输入SHA256='c' * 64)),
            ('unauthorized_online', lambda r: r['同图对比候选'][1].update(是否在线服务=True, 外发与费用已授权=False)),
            ('winner_failed_process', lambda r: r['同图对比候选'][0].update(满足工艺与可编辑要求=False)),
            ('hidden_bitmap_lost', lambda r: r['验收'].update(隐藏参考位图后纹样完整=False)),
            ('frame_only_artwork', lambda r: r['验收'].update(仅有外框无内部纹样=True)),
            ('embedded_bitmap_fake_vector', lambda r: r['验收'].update(含嵌入位图冒充纯矢量=True)),
        ):
            with self.subTest(case=label):
                bad = copy.deepcopy(valid_vec)
                mut(bad)
                with self.assertRaises(ValueError):
                    geometry.verify_vectorization_record(bad)

    def test_ai_multipage_per_page_size_swap_04_3(self):
        # 水脉通关文牒: Page 1 cover spread 280x210, Page 2 inner page 140x210
        good_pdf = _make_multipage_pdf(self.root / 'booklet_ok.pdf', [(280, 210, 3), (140, 210, 3)])
        swapped_pdf = _make_multipage_pdf(self.root / 'booklet_swapped.pdf', [(140, 210, 3), (280, 210, 3)])
        expected = {1: (280, 210, 3), 2: (140, 210, 3)}
        self.assertEqual(check_flow.inspect_pdf(good_pdf, page_sizes=expected)['状态'], '通过')
        res_swap = check_flow.inspect_pdf(swapped_pdf, page_sizes=expected)
        self.assertEqual(res_swap['状态'], '不通过')
        joined = ' '.join(res_swap['命中项'])
        self.assertIn('第1页', joined)
        self.assertIn('第2页', joined)

    def test_cdr_reopen_water_rhyme_bag_and_loss_stage_locator_05_3(self):
        d13_items = ['蓝款袋身', '红款袋身', '绿款袋身', '长方挂饰', '圆形挂饰']
        ok_rec = {
            '用途': '含纹样工程稿',
            '版本复开': [
                {'角色': '主稿', '目标版本': 'CDR 2024', '已复开': True, '页面尺寸一致': True, '可选曲线节点': True,
                 '隐藏参考位图后纹样存在': True, '应含D13清单': d13_items, '复开实见D13清单': d13_items, '已在接收版本验证': True},
                {'角色': '降级兼容稿', '目标版本': 'CDR X8', '已复开': True, '页面尺寸一致': True, '可选曲线节点': True,
                 '隐藏参考位图后纹样存在': True, '应含D13清单': d13_items, '复开实见D13清单': d13_items, '已在接收版本验证': False},
            ],
            '环节对照': {'源图': True, '描摹结果': True, '导入主稿': True, '降级兼容稿': True},
        }
        res_ok = geometry.audit_cdr_reopen(ok_rec)
        self.assertEqual(res_ok['状态'], '通过')
        self.assertEqual(len(res_ok['待验证声明']), 1)

        # Counterexample 1: Compatibility CDR hides reference bitmap -> only outer cut frame remains -> pinpoints 降级兼容稿
        import copy
        bad_compat = copy.deepcopy(ok_rec)
        bad_compat['版本复开'][1]['隐藏参考位图后纹样存在'] = False
        bad_compat['环节对照']['降级兼容稿'] = False
        res_bad = geometry.audit_cdr_reopen(bad_compat)
        self.assertEqual(res_bad['状态'], '不通过')
        self.assertEqual(res_bad['首个丢失环节'], '降级兼容稿')

        # Counterexample 2: Primary CDR missing 1 pendant D13 item
        bad_missing = copy.deepcopy(ok_rec)
        bad_missing['版本复开'][0]['复开实见D13清单'] = d13_items[:-1]
        bad_missing['环节对照']['导入主稿'] = False
        res_miss = geometry.audit_cdr_reopen(bad_missing)
        self.assertEqual(res_miss['状态'], '不通过')
        self.assertEqual(res_miss['首个丢失环节'], '导入主稿')
        self.assertTrue(any('圆形挂饰' in x for x in res_miss['问题']))

        # Positive check: Pure die-line CDR has no decorative patterns -> MUST NOT false alarm
        pure_die = {
            '用途': '纯刀版',
            '版本复开': [
                {'角色': '主稿', '目标版本': 'CDR 2024', '已复开': True, '页面尺寸一致': True, '可选曲线节点': True,
                 '隐藏参考位图后纹样存在': False, '已在接收版本验证': True},
            ],
        }
        self.assertEqual(geometry.audit_cdr_reopen(pure_die)['状态'], '通过')


if __name__ == '__main__':
    unittest.main()

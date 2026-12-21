"""Illustrator AI recipe boundaries and protocol. Does not launch an application.

Covers: out-of-bounds / injection / duplicate names / non-finite sizes / invalid CMYK /
geometric degeneracy / reversed & crossing cut lines / self-intersection / legitimate
cross-layer registration / fill+stroke vs duplicate stroke / boolean area / bleed box /
cut-line exclusion / file tampering / refuse overwrite / no write replay.

Boolean area truth only covers axis-aligned rectangles; non-rectangle Pathfinder has no
general closed-form truth here (see the handoff note), so it is left out on purpose.
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from xml.etree import ElementTree as ET

MCP = Path(__file__).resolve().parents[1] / 'plugins/product-ref/mcp'
sys.path.insert(0, str(MCP))
import illustrator as ai
import server

COMPOSE = 'studio_ai_compose'
INSPECT = 'studio_ai_inspect'


def job(**over):
    base = dict(
        output='样稿', width_mm=100, height_mm=150, bleed_mm=3,
        layers=[
            dict(name='底纹', items=[
                dict(kind='rect', name='纸色', box=[0, 0, 100, 150], fill=[0, 0, 0, 0]),
            ]),
            dict(name='CUT', items=[
                dict(kind='path', name='裁切', nodes=[[0, 0], [100, 0], [100, 150], [0, 150]],
                     closed=True, stroke=[0, 100, 0, 0], mm=0.25),
            ]),
        ],
    )
    base.update(over)
    return base


def _svg(markup):
    return ET.fromstring(markup)


def _print_pdf(path, w_mm=100, h_mm=150, bleed_mm=3, rgb=False, with_text=False):
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, FloatObject, NameObject
    pt = 72.0 / 25.4
    mw, mh = (w_mm + 2 * bleed_mm) * pt, (h_mm + 2 * bleed_mm) * pt
    tx0, ty0 = bleed_mm * pt, bleed_mm * pt
    writer = PdfWriter()
    page = writer.add_blank_page(width=mw, height=mh)
    page[NameObject('/BleedBox')] = ArrayObject([FloatObject(0), FloatObject(0), FloatObject(mw), FloatObject(mh)])
    page[NameObject('/TrimBox')] = ArrayObject([FloatObject(tx0), FloatObject(ty0), FloatObject(tx0 + w_mm * pt), FloatObject(ty0 + h_mm * pt)])
    ops = ['1 0 0 rg 10 10 20 20 re f'] if rgb else ['0 0 0 1 k 10 10 20 20 re f']
    if with_text:
        ops.append('BT (hello) Tj ET')
    stream = DecodedStreamObject()
    stream.set_data('\n'.join(ops).encode('ascii'))
    page[NameObject('/Contents')] = writer._add_object(stream)
    with open(path, 'wb') as f:
        writer.write(f)


class AiCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        work = patch.dict(os.environ, WENCHUANG_AI_ROOT=str(self.root))
        work.start()
        self.addCleanup(work.stop)

    def test_tools_registered(self):
        names = [t['name'] for t in ai.TOOLS]
        self.assertIn(COMPOSE, names)
        self.assertIn(INSPECT, names)
        self.assertIn(COMPOSE, [t['name'] for t in server.TOOLS])

    def test_no_code_injection(self):
        for bad in [dict(output='../任意位置'), dict(output='CON'), dict(output='A:B'),
                    dict(output='设计资源库/x'), dict(output='a/b')]:
            with self.assertRaises(ValueError):
                ai.validate(COMPOSE, {**job(), **bad})
        # 图层名与对象名里的脚本/路径注入
        for field in ('name',):
            j = copy.deepcopy(job())
            j['layers'][0][field] = '../x'
            with self.assertRaises(ValueError):
                ai.validate(COMPOSE, j)

    def test_out_of_bounds(self):
        for bad in [dict(width_mm=1501), dict(height_mm=4), dict(bleed_mm=51),
                    dict(layers=[dict(name='底纹', items=[dict(kind='rect', name='纸色', box=[3001, 0, 100, 150], fill=[0, 0, 0, 0])])])]:
            with self.assertRaises(ValueError):
                ai.validate(COMPOSE, {**job(), **bad})

    def test_non_finite(self):
        for bad in [dict(width_mm=float('nan')), dict(height_mm=float('inf')),
                    dict(bleed_mm=float('-inf'))]:
            with self.assertRaises(ValueError):
                ai.validate(COMPOSE, {**job(), **bad})
        j = copy.deepcopy(job())
        j['layers'][0]['items'][0]['box'][0] = float('nan')
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)

    def test_invalid_cmyk(self):
        for field, val in [('fill', [0, 0, 0, 101]), ('stroke', [-1, 0, 0, 0])]:
            j = copy.deepcopy(job())
            if field == 'fill':
                j['layers'][0]['items'][0][field] = val
            else:
                j['layers'][1]['items'][0][field] = val
            with self.assertRaises(ValueError):
                ai.validate(COMPOSE, j)

    def test_duplicate_names(self):
        j = copy.deepcopy(job())
        j['layers'].append(copy.deepcopy(j['layers'][0]))
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)
        j = copy.deepcopy(job())
        j['layers'][0]['items'].append(copy.deepcopy(j['layers'][0]['items'][0]))
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)

    def test_geometric_degeneracy(self):
        for nodes in ([[0, 0], [0, 0]], [[0, 0]]):
            j = copy.deepcopy(job())
            j['layers'][1]['items'][0]['nodes'] = nodes
            with self.assertRaises(ValueError):
                ai.validate(COMPOSE, j)
        # 重复锚点
        j = copy.deepcopy(job())
        j['layers'][1]['items'][0]['nodes'] = [[0, 0], [100, 0], [100, 0], [0, 150]]
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)

    def test_self_intersection(self):
        j = copy.deepcopy(job())
        j['layers'][1]['items'][0]['nodes'] = [[0, 0], [10, 10], [0, 10], [10, 0]]  # 蝴蝶结自交
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)

    def test_open_cut_line_rejected(self):
        j = copy.deepcopy(job())
        j['layers'][1]['items'][0]['closed'] = False
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)

    def test_text_in_cut_layer_rejected(self):
        j = copy.deepcopy(job())
        j['layers'][1]['items'][0] = dict(kind='text', name='题名', at=[10, 10], text='测', font='SimSun', size=10)
        with self.assertRaises(ValueError):
            ai.validate(COMPOSE, j)

    def test_rect_boolean_area(self):
        # 底矩形 22x16 与顶矩形 18x16，交集 120mm²；理论值 union 520 / subtract 232 / intersect 120 / exclude 400
        for op, expected in [('union', 520), ('subtract', 232), ('intersect', 120), ('exclude', 400)]:
            obj = dict(kind='boolean', op=op, inputs=[
                dict(kind='rect', box=[6, 10, 22, 16]),
                dict(kind='rect', box=[16, 16, 18, 16]),
            ])
            self.assertAlmostEqual(ai.rect_area(obj), expected, places=3)
        # 非矩形无真值 → None
        obj = dict(kind='boolean', op='union', inputs=[
            dict(kind='path', nodes=[[0, 0], [10, 0], [10, 10]], closed=True),
            dict(kind='rect', box=[4, 0, 18, 16]),
        ])
        self.assertIsNone(ai.rect_area(obj))

    def test_svg_fill_stroke_and_adjacent_fill_ok(self):
        # 刻意填色+描边、相邻填充共边，均不应报「普通图稿含重叠边」
        for body in (
            '<g id="ART"><path d="M10 10 L50 10 L50 30 L10 30 Z" fill="red"/><path d="M10 10 L50 10" fill="none" stroke="black"/></g>',
            '<g id="ART"><path d="M10 10 L50 10 L50 30 L10 30 Z" fill="red"/><path d="M50 10 L90 10 L90 30 L50 30 Z" fill="blue"/></g>',
        ):
            root = _svg('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="150mm" viewBox="0 0 100 150">'
                        + body + '</svg>')
            *_, findings = ai.geometry.svg_data(root)
            self.assertNotIn('普通图稿含重叠边，请核对叠印及挖空', findings)

    def test_svg_duplicate_stroke_flagged(self):
        root = _svg('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="150mm" viewBox="0 0 100 150">'
                    '<g id="ART"><path d="M10 10 L50 10" fill="none" stroke="black"/>'
                    '<path d="M10 10 L50 10" fill="none" stroke="black"/></g></svg>')
        *_, findings = ai.geometry.svg_data(root)
        self.assertIn('普通图稿含重叠边，请核对叠印及挖空', findings)

    def test_svg_reversed_cut_line(self):
        # 反向重复刀线应被 conflicts 拦截
        issues = ai.geometry.conflicts({'CUT': ai.geometry.edges([(0, 0), (10, 0), (0, 0), (10, 0)])})
        self.assertTrue(issues)

    def test_svg_cross_layer_registration(self):
        # data-align 一致 → 通过；不一致 → 报跨层轮廓不一致
        base = ('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="150mm" viewBox="0 0 100 150">'
                '<g id="CUT">{}</g><g id="CUT2">{}</g></svg>')
        good = base.format(
            '<path d="M0 0 L100 0" fill="none" stroke="red" data-align="A"/>',
            '<path d="M0 0 L100 0" fill="none" stroke="red" data-align="A"/>')
        *_, findings = ai.geometry.svg_data(_svg(good))
        self.assertNotIn('跨层同标记轮廓不一致 A', findings)
        bad = base.format(
            '<path d="M0 0 L100 0" fill="none" stroke="red" data-align="A"/>',
            '<path d="M1 1 L99 1" fill="none" stroke="red" data-align="A"/>')
        *_, findings = ai.geometry.svg_data(_svg(bad))
        self.assertTrue(any('跨层同标记轮廓不一致' in f for f in findings))

    def test_pdf_bleed_box_and_content(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            good = td / 'good.pdf'
            _print_pdf(good)
            spec = dict(width_mm=100, height_mm=150, bleed_mm=3)
            pdf = ai.pdf_check(good, spec, False)
            self.assertAlmostEqual(pdf['trim_mm'][0], 100, places=2)
            self.assertAlmostEqual(pdf['bleed_mm'][0], 3, places=2)
            self.assertEqual(pdf['findings'], [])
            # RGB 与未转曲文字应被拒绝
            _print_pdf(td / 'rgb.pdf', rgb=True)
            with self.assertRaisesRegex(ValueError, 'RGB|未转曲'):
                ai.pdf_check(td / 'rgb.pdf', spec, False)
            _print_pdf(td / 'text.pdf', with_text=True)
            with self.assertRaisesRegex(ValueError, 'RGB|未转曲'):
                ai.pdf_check(td / 'text.pdf', spec, False)

    def test_operate_refuses_overwrite(self):
        (self.root / '样稿').mkdir()
        app = Mock()
        with self.assertRaisesRegex(ValueError, '已存在'):
            ai.operate(app, COMPOSE, job())
        app.DoJavaScript.assert_not_called()

    def test_inspect_manifest_edited(self):
        folder = self.root / '样稿'
        folder.mkdir()
        files = {n: 'wrong' for n in ('master.ai', 'print.pdf', 'paths.svg', 'preview.png')}
        (folder / 'verification.json').write_text(json.dumps(dict(job=job(), files=files)), encoding='utf8')
        (folder / 'master.ai').write_text('changed', encoding='utf8')
        app = Mock()
        with self.assertRaisesRegex(ValueError, '已更改'):
            ai.operate(app, INSPECT, dict(output='样稿'))
        app.DoJavaScript.assert_not_called()

    def test_write_never_replays(self):
        a = server.Adapter('Illustrator')
        self.assertEqual(a.desktop_job(ai, 'Illustrator', COMPOSE, job())['state'], 'offline')
        a.proc = Mock()
        a.proc.poll.return_value = None
        with patch.object(a, 'once', return_value={'state': 'timeout'}) as submit:
            self.assertEqual(a.desktop_job(ai, 'Illustrator', COMPOSE, job())['state'], 'timeout')
            submit.assert_called_once()

    def test_stage_helper(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            self.assertEqual(ai._stage(p), '')
            (p / 'stage.txt').write_text('save AI', encoding='utf8')
            self.assertEqual(ai._stage(p), 'save AI')


if __name__ == '__main__':
    unittest.main()

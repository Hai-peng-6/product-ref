"""CorelDRAW recipe boundaries and protocol. Does not launch CorelDRAW."""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

MCP = Path(__file__).resolve().parents[1] / 'plugins/product-ref/mcp'
sys.path.insert(0, str(MCP))
import cdr
import server

COMPOSE = 'studio_cdr_compose'
INSPECT = 'studio_cdr_inspect'


def job(**over):
    base = dict(
        output='刀版样稿', width_mm=100, height_mm=150, bleed_mm=3, version=20,
        layers=[
            dict(name='ART', items=[dict(kind='rect', name='底色', box=[0, 0, 100, 150], fill=[2, 3, 9, 0])]),
            dict(name='FOIL', items=[dict(kind='rect', name='烫金框', box=[5, 5, 90, 140], stroke=[0, 20, 60, 0], mm=0.3)]),
            dict(name='CUT', items=[
                dict(kind='rect', name='外形', box=[0, 0, 100, 150], stroke=[0, 100, 0, 0], mm=0.25),
                dict(kind='path', name='环', nodes=[[10, 10], [90, 10], [90, 140], [10, 140]],
                     closed=True, stroke=[0, 100, 0, 0], mm=0.25)]),
            dict(name='FOLD', items=[dict(kind='path', name='折线', nodes=[[10, 75], [90, 75]],
                                          closed=False, stroke=[0, 0, 100, 0], mm=0.25)]),
        ],
    )
    base.update(over)
    return base


class CdrCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        work = patch.dict(os.environ, WENCHUANG_CDR_ROOT=str(self.root))
        work.start()
        self.addCleanup(work.stop)

    def test_tools_registered(self):
        names = [t['name'] for t in cdr.TOOLS]
        self.assertIn(COMPOSE, names)
        self.assertIn(INSPECT, names)
        self.assertIn(COMPOSE, [t['name'] for t in server.TOOLS])
        self.assertEqual(len(server.TOOLS), 9)

    def test_no_code_injection(self):
        for bad in [dict(output='../x'), dict(output='CON'), dict(output='A:B'), dict(output='a/b')]:
            with self.assertRaises(ValueError):
                cdr.validate(COMPOSE, {**job(), **bad})
        j = copy.deepcopy(job())
        j['layers'][0]['name'] = '../x'
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_out_of_bounds(self):
        for bad in [dict(width_mm=1501), dict(height_mm=4), dict(bleed_mm=51), dict(version=13)]:
            with self.assertRaises(ValueError):
                cdr.validate(COMPOSE, {**job(), **bad})
        j = copy.deepcopy(job())
        j['layers'][0]['items'][0]['box'] = [3001, 0, 100, 150]
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_non_finite(self):
        for bad in [dict(width_mm=float('nan')), dict(height_mm=float('inf'))]:
            with self.assertRaises(ValueError):
                cdr.validate(COMPOSE, {**job(), **bad})

    def test_invalid_cmyk(self):
        j = copy.deepcopy(job())
        j['layers'][0]['items'][0]['fill'] = [0, 0, 0, 101]
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_duplicate_names(self):
        j = copy.deepcopy(job())
        j['layers'].append(copy.deepcopy(j['layers'][0]))
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)
        j = copy.deepcopy(job())
        j['layers'][0]['items'].append(copy.deepcopy(j['layers'][0]['items'][0]))
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_cut_must_close(self):
        j = copy.deepcopy(job())
        j['layers'][2]['items'][1]['closed'] = False
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_cut_must_not_fill(self):
        j = copy.deepcopy(job())
        j['layers'][2]['items'][0]['fill'] = [0, 0, 0, 100]
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_self_intersection(self):
        j = copy.deepcopy(job())
        j['layers'][2]['items'][1]['nodes'] = [[0, 0], [10, 10], [0, 10], [10, 0]]
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_foil_and_screen_widths(self):
        j = copy.deepcopy(job())
        j['layers'][1]['items'][0]['mm'] = 0.2
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)
        j = copy.deepcopy(job())
        j['layers'].append(dict(name='SCREEN', items=[dict(kind='path', name='丝印线', nodes=[[0, 0], [10, 0]],
                                                           closed=False, stroke=[0, 0, 0, 100], mm=0.25)]))
        with self.assertRaises(ValueError):
            cdr.validate(COMPOSE, j)

    def test_fold_open_allowed(self):
        cdr.validate(COMPOSE, job())  # 折线开口不报错

    def test_same_ring(self):
        ring = [[10, 10], [90, 10], [90, 140], [10, 140]]
        self.assertTrue(cdr._same_ring(ring, [[10, 140], [10, 10], [90, 10], [90, 140]]))
        self.assertFalse(cdr._same_ring(ring, [[10, 10], [90, 10], [90, 140]]))
        self.assertFalse(cdr._same_ring(ring, [[10, 10], [90, 10], [90, 141], [10, 140]]))

    def test_refuse_overwrite(self):
        (self.root / '刀版样稿').mkdir()
        app = Mock()
        with self.assertRaisesRegex(ValueError, '已存在'):
            cdr.operate(app, COMPOSE, job())

    def test_manifest_edited(self):
        folder = self.root / '刀版样稿'
        folder.mkdir()
        (folder / 'verification.json').write_text(
            json.dumps(dict(job=job(), files={'master.cdr': 'wrong', 'master_cdr20.cdr': 'wrong'}), ensure_ascii=False),
            encoding='utf8')
        (folder / 'master.cdr').write_text('changed', encoding='utf8')
        with self.assertRaisesRegex(ValueError, '已更改'):
            cdr.operate(Mock(), INSPECT, dict(output='刀版样稿'))

    def test_write_never_replays(self):
        adapter = server.Adapter('CorelDRAW')
        self.assertEqual(adapter.desktop_job(cdr, 'CorelDRAW', COMPOSE, job())['state'], 'offline')
        adapter.proc = Mock()
        adapter.proc.poll.return_value = None
        with patch.object(adapter, 'once', return_value={'state': 'timeout'}) as submit:
            self.assertEqual(adapter.desktop_job(cdr, 'CorelDRAW', COMPOSE, job())['state'], 'timeout')
            submit.assert_called_once()


if __name__ == '__main__':
    unittest.main()

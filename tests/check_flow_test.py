import json, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
import check_flow, scope


def make_clean_project(product='帆布袋', **extra):
    params = {
        '产品': {'值': product, '状态': '用户明确', '依据': product},
        '尺寸': {'值': [100, 150], '状态': '用户明确', '依据': '100 × 150 mm'},
        '形状': {'值': '矩形', '状态': '用户明确', '依据': '矩形'},
        '出血': {'值': '3 mm', '状态': '用户明确', '依据': '3 mm'},
        '工艺': {'值': '常规四色印刷', '状态': '用户明确', '依据': '常规四色印刷'},
        '交付格式': {'值': 'PDF 和 CDR', '状态': '用户明确', '依据': 'PDF 和 CDR'},
    }
    for k, v in extra.items():
        params[k] = {'值': v, '状态': '用户明确', '依据': str(v)}
    return {
        '项目': f'{product}自检项目',
        '参数': params,
        '选定编号': 'A',
        '方案': [{
            '编号': 'A',
            '名称': '主方案',
            '立意': '测试立意',
            '构图': '测试构图',
            '工艺': params['工艺']['值'],
            '取舍': '测试取舍',
            '验证': '打样核对',
        }],
    }


def make_pdf(path, w_mm=100, h_mm=150, bleed_mm=3, rgb=False, rich_black=False, with_text=False, title=''):
    """Generate a real PDF with explicit MediaBox/BleedBox/TrimBox for preflight tests."""
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject

    pt = 72.0 / 25.4
    mw, mh = (w_mm + 2 * bleed_mm + 4) * pt, (h_mm + 2 * bleed_mm + 4) * pt
    bx0, by0 = 2 * pt, 2 * pt
    bx1, by1 = bx0 + (w_mm + 2 * bleed_mm) * pt, by0 + (h_mm + 2 * bleed_mm) * pt
    tx0, ty0 = bx0 + bleed_mm * pt, by0 + bleed_mm * pt
    tx1, ty1 = tx0 + w_mm * pt, ty0 + h_mm * pt

    w = PdfWriter()
    page = w.add_blank_page(width=mw, height=mh)
    page[NameObject('/BleedBox')] = ArrayObject([FloatObject(bx0), FloatObject(by0), FloatObject(bx1), FloatObject(by1)])
    page[NameObject('/TrimBox')] = ArrayObject([FloatObject(tx0), FloatObject(ty0), FloatObject(tx1), FloatObject(ty1)])

    ops = []
    if rgb:
        ops.append('1 0 0 rg 10 10 20 20 re f')
    elif rich_black:
        ops.append('0.2 0.2 0.2 1 k 10 10 20 20 re f')
    else:
        ops.append('0 0 0 1 k 10 10 20 20 re f')
    if with_text:
        ops.append('BT (hello) Tj ET')
    stream = DecodedStreamObject()
    stream.set_data('\n'.join(ops).encode('ascii'))
    page[NameObject('/Contents')] = w._add_object(stream)
    if title:
        w.add_metadata({'/Title': title})
    with open(path, 'wb') as f:
        w.write(f)


class CheckFlowCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = scope.library()

    def test_pdf_preflight_good_and_bad(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            good = td / 'good.pdf'
            make_pdf(good, w_mm=100, h_mm=150, bleed_mm=3)
            res_good = check_flow.inspect_pdf(good, size=(100, 150, 3))
            self.assertEqual(res_good['状态'], '通过', res_good)

            bad = td / 'bad.pdf'
            make_pdf(bad, w_mm=98, h_mm=150, bleed_mm=1, rgb=True, with_text=True)
            res_bad = check_flow.inspect_pdf(bad, size=(100, 150, 3))
            self.assertEqual(res_bad['状态'], '不通过')
            joined = ' '.join(res_bad['命中项'])
            self.assertIn('RGB', joined)
            self.assertIn('出血不足', joined)
            self.assertIn('成品尺寸不符', joined)
            self.assertIn('转曲', joined)

            rich = td / 'rich.pdf'
            make_pdf(rich, w_mm=100, h_mm=150, bleed_mm=3, rich_black=True)
            res_rich = check_flow.inspect_pdf(rich, size=(100, 150, 3))
            self.assertEqual(res_rich['状态'], '不通过')
            self.assertTrue(any('复合黑' in x for x in res_rich['命中项']))

    def test_svg_preflight_good_and_bad(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            good_svg = td / 'good.svg'
            good_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="150mm" viewBox="0 0 100 150">'
                '<g id="CUT"><path d="M0 0 L100 0 L100 150 L0 150 Z" fill="none" stroke="red" stroke-width="0.2mm"/></g>'
                '<g id="FOIL"><path d="M10 10 L50 10" fill="none" stroke="gold" stroke-width="0.3mm"/></g>'
                '</svg>', encoding='utf8'
            )
            res_good = check_flow.inspect_svg(good_svg)
            self.assertEqual(res_good['状态'], '通过', res_good)

            bad_svg = td / 'bad.svg'
            bad_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="150mm" viewBox="0 0 100 150">'
                '<g id="CUT">'
                '<path d="M0 0 L100 0" fill="none" stroke="red" stroke-width="0.2mm" data-align="A"/>'
                '<path d="M0 0 L100 0" fill="none" stroke="red" stroke-width="0.2mm"/>'
                '</g>'
                '<g id="CUT2"><path d="M1 1 L99 1 Z" fill="none" stroke="red" data-align="A"/></g>'
                '<g id="FOIL"><path d="M10 10 L50 10" fill="none" stroke="gold" stroke-width="0.2mm"/></g>'
                '<g id="SCREEN"><path d="M10 20 L50 20" fill="none" stroke="black" stroke-width="0.25mm"/></g>'
                '<text x="5" y="5">未转曲</text>'
                '<g id="NOTE">禁止投产</g>'
                '</svg>', encoding='utf8'
            )
            res_bad = check_flow.inspect_svg(bad_svg)
            self.assertEqual(res_bad['状态'], '不通过')
            joined = ' '.join(res_bad['命中项'])
            self.assertIn('未闭合刀线', joined)
            self.assertIn('重复刀线', joined)
            self.assertIn('跨层同标记轮廓不一致', joined)
            self.assertIn('烫金描边须大于 0.2 mm', joined)
            self.assertIn('丝印描边小于 0.3 mm', joined)
            self.assertIn('转曲', joined)
            self.assertIn('禁止投产', joined)

    def test_deliverables_reference_blocking_and_safe_pack(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            deliver = td / '交付区'
            deliver.mkdir()
            make_pdf(deliver / '正式稿.pdf', w_mm=100, h_mm=150, bleed_mm=3)
            (deliver / '正式稿.cdr').write_bytes(b'CDR-PLACEHOLDER')
            (deliver / '通用矩形_参考.svg').write_text('<svg/>', encoding='utf8')
            (deliver / 'temp.tmp').write_text('tmp', encoding='utf8')
            d = make_clean_project()
            rep = check_flow.self_check(d, chosen='A', deliver_dir=deliver, db=self.db)
            self.assertEqual(rep['自检结论'], '不通过')
            self.assertTrue(any('禁投参考稿' in x['项目'] for x in rep['阻断项']))
            # Verify library cannot be used as deliver_dir
            with self.assertRaisesRegex(ValueError, '禁止将设计资源库'):
                check_flow.scan_deliverables(scope.LIB)
            # Safe packaging excludes reference & tmp files
            self.assertTrue(any('格式无效' in x['项目'] for x in rep['阻断项']))
            with self.assertRaises(ValueError):
                check_flow.pack_deliverables(deliver, td/'out_pack',rep)
            with self.assertRaises(ValueError):
                check_flow.handle_user_check(rep,'通过')

    def test_professional_url_validation_in_selfcheck(self):
        d = make_clean_project(product='金属冰箱贴', 材质='锌合金', 工艺='烫金', 工艺线宽='0.3 mm', 包装='无包装', 印刷='否', 交付格式='PDF')
        bad = check_flow.self_check(d, chosen='A', context={'专业网站来源': [{'模块': 'T3', '网址': 'invalid-url'}]}, db=self.db)
        self.assertEqual(bad['自检结论'], '不通过')
        self.assertTrue(any('网址无效' in x['项目'] for x in bad['阻断项']))

        good = check_flow.self_check(
            d, chosen='A',
            context={'专业网站来源': [{'模块': 'T3', '网址': 'https://example.org/foil-spec'}, {'模块': 'T4', '网址': 'https://example.org/magnet-spec'}]},
            db=self.db,
        )
        self.assertNotEqual(good['自检结论'], '不通过')
        self.assertEqual(good['专业网站校验网址']['T3'], ['https://example.org/foil-spec'])

    def test_user_reject_inquiry_and_stage_recommendations(self):
        d = make_clean_project()
        rep = check_flow.self_check(d, chosen='A', db=self.db)
        ask = check_flow.handle_user_check(rep, verdict='不通过', reason='PDF 印刷出血不足，文字未转曲')
        self.assertTrue(ask['需要继续询问'])
        self.assertEqual([o['值'] for o in ask['待用户决策']['问题1_处理方式']['选项']], ['修改', '重做'])
        rec_ids = [x['编号'] for x in ask['待用户决策']['问题2_重新定位流程位置']['推荐定位']]
        self.assertIn('T2', rec_ids)

        ask_3d = check_flow.handle_user_check(rep, verdict='不通过', reason='3D 白模和三视图造型需要重调')
        self.assertEqual(ask_3d['待用户决策']['问题2_重新定位流程位置']['推荐定位'][0]['编号'], 'T5')

    def test_user_reject_modify_and_redo_relocation(self):
        d = make_clean_project()
        rep = check_flow.self_check(d, chosen='A', db=self.db)
        mod = check_flow.handle_user_check(rep, verdict='不通过', action='修改', target_stage='T2', reason='调整出血为 3 mm')
        self.assertFalse(mod['需要继续询问'])
        self.assertEqual(mod['处理方式'], '修改')
        self.assertEqual(mod['重新定位']['目标节点'], 'T2')
        self.assertEqual(mod['重新定位']['下一检查轮次'], 2)
        self.assertTrue(any('局部修改' in s for s in mod['续跑步骤']))
        self.assertEqual(len(mod['历史记录']), 1)

        redo = check_flow.handle_user_check(rep, verdict='不通过', action='重做', target_stage='STEP-04', reason='整体更换文化方案方向')
        self.assertFalse(redo['需要继续询问'])
        self.assertEqual(redo['处理方式'], '重做')
        self.assertEqual(redo['重新定位']['目标节点'], 'STEP-04')
        self.assertIn('STEP-05', redo['重新定位']['受影响下游'])
        self.assertTrue(any('新建下一版本号目录' in s for s in redo['续跑步骤']))

        with self.assertRaises(ValueError):
            check_flow.handle_user_check(rep, verdict='未知')
        with self.assertRaises(ValueError):
            check_flow.handle_user_check(rep, verdict='不通过', action='跳过', target_stage='T2')
        with self.assertRaises(ValueError):
            check_flow.handle_user_check(rep, verdict='不通过', action='修改', target_stage='NO_SUCH_STAGE')

    def test_cli_full_reject_modify_and_pass_pack_loop(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            proj_file = td / '项目.json'
            proj_file.write_text(json.dumps(make_clean_project(), ensure_ascii=False, indent=2), encoding='utf8')
            deliver = td / '交付区'
            deliver.mkdir()
            # Round 1: bad PDF (RGB) + missing CDR -> selfcheck fails
            make_pdf(deliver / '帆布袋.pdf', w_mm=100, h_mm=150, bleed_mm=3, rgb=True)

            sc1 = td / '自检_v01'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'selfcheck', '--input', str(proj_file), '--deliver', str(deliver), '--out', str(sc1)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            sc1_data = json.loads((sc1 / '自检与检查单.json').read_text('utf8'))
            self.assertEqual(sc1_data['检查轮次'], 1)
            self.assertEqual(sc1_data['自检结论'], '不通过')

            # User rejects without action -> asks 修改/重做 and stage
            fb_ask = td / '复核询问_v01'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'feedback', '--input', str(sc1 / '自检与检查单.json'), '--verdict', '不通过', '--reason', 'PDF 为 RGB 且缺 CDR', '--out', str(fb_ask)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            ask_data = json.loads((fb_ask / '检查流转.json').read_text('utf8'))
            self.assertTrue(ask_data['需要继续询问'])

            # User chooses 修改 + T2 -> relocates to T2 and advances next round to 2
            fb_rel = td / '复核定位_v01'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'feedback', '--input', str(sc1 / '自检与检查单.json'), '--verdict', '不通过', '--action', '修改', '--stage', 'T2', '--reason', '改为 CMYK 并补齐 CDR', '--out', str(fb_rel)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            rel_data = json.loads((fb_rel / '检查流转.json').read_text('utf8'))
            self.assertEqual(rel_data['重新定位']['目标节点'], 'T2')
            self.assertEqual(rel_data['重新定位']['下一检查轮次'], 2)

            # Fix deliverables -> Round 2 selfcheck with --prev
            make_pdf(deliver / '帆布袋.pdf', w_mm=100, h_mm=150, bleed_mm=3, rgb=False)
            # Minimal RIFF container fixture exercises the header check, not CorelDRAW content.
            body=b'CDRK' + b'LIST' + (4).to_bytes(4,'little') + b'doc '
            (deliver/'帆布袋.cdr').write_bytes(b'RIFF'+len(body).to_bytes(4,'little')+body)
            sc2 = td / '自检_v02'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'selfcheck', '--input', str(proj_file), '--deliver', str(deliver), '--prev', str(fb_rel / '检查流转.json'), '--out', str(sc2)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            sc2_data = json.loads((sc2 / '自检与检查单.json').read_text('utf8'))
            self.assertEqual(sc2_data['检查轮次'], 2)
            self.assertEqual(sc2_data['自检结论'], '带提醒通过')  # CDR proprietary format reminder

            # Round 2 user approves + packs deliverables safely
            fb_pass = td / '最终交付_v02'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'feedback', '--input', str(sc2 / '自检与检查单.json'), '--verdict', '通过', '--pack', '--reason', '核对无误，准予打包', '--out', str(fb_pass)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            pass_data = json.loads((fb_pass / '检查流转.json').read_text('utf8'))
            self.assertEqual(pass_data['用户检查结论'], '通过')
            self.assertEqual(len(pass_data['历史记录']), 2)
            zip_path = Path(pass_data['打包结果']['压缩包路径'])
            self.assertTrue(zip_path.is_file())
            with zipfile.ZipFile(zip_path) as z:
                self.assertEqual(set(z.namelist()), {'帆布袋.pdf', '帆布袋.cdr'})


if __name__ == '__main__':
    unittest.main()

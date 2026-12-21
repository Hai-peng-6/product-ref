import json, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
import check_flow, publish_flow, route, scope


def make_project(product='帆布袋', **extra):
    params = {
        '产品': {'值': product, '状态': '用户明确', '依据': product},
        '尺寸': {'值': [100, 150], '状态': '用户明确', '依据': '100 × 150 mm'},
        '形状': {'值': '矩形', '状态': '用户明确', '依据': '矩形'},
        '出血': {'值': '3 mm', '状态': '用户明确', '依据': '3 mm'},
        '工艺': {'值': '常规四色印刷', '状态': '用户明确', '依据': '常规四色印刷'},
        '交付格式': {'值': 'PDF', '状态': '用户明确', '依据': 'PDF'},
    }
    for k, v in extra.items():
        params[k] = {'值': v, '状态': '用户明确', '依据': str(v)}
    return {
        '项目': f'{product}正式案例',
        '参数': params,
        '风格': {'方向': '简洁版画', '色板': ['#173955', '#F2E7CF']},
        '选定编号': 'A',
        '方案': [{
            '编号': 'A',
            '名称': '最终定稿',
            '立意': '测试立意',
            '构图': '测试构图',
            '工艺': params['工艺']['值'],
            '取舍': '测试取舍',
            '验证': '实物打样通过',
        }],
    }


def make_clean_pdf(path, w_mm=100, h_mm=150, bleed_mm=3):
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, FloatObject, NameObject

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
    stream = DecodedStreamObject()
    stream.set_data(b'0 0 0 1 k 10 10 20 20 re f')
    page[NameObject('/Contents')] = w._add_object(stream)
    with open(path, 'wb') as f:
        w.write(f)


class PublishFlowCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = scope.library()

    def test_reject_non_approved_and_forbid_library_paths(self):
        d = make_project()
        rep = check_flow.self_check(d, chosen='A', db=self.db)
        fb_no = check_flow.handle_user_check(rep, verdict='不通过', action='修改', target_stage='T2', reason='重改出血')
        with self.assertRaises(ValueError):
            check_flow.handle_user_check(rep, verdict='通过')
        fb_yes={'用户检查结论':'通过'}
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            with self.assertRaisesRegex(ValueError, '通过'):
                publish_flow.publish_and_inject(fb_no, td / 'out', td / 'vault', project_data=d, selfcheck_data=rep)
            with self.assertRaisesRegex(ValueError, '设计资源库原件目录'):
                publish_flow.publish_and_inject(fb_yes, td / 'out', scope.LIB, project_data=d, selfcheck_data=rep)
            with self.assertRaisesRegex(ValueError, '设计资源库原件目录'):
                publish_flow.publish_and_inject(fb_yes, scope.LIB / 'out', td / 'vault', project_data=d, selfcheck_data=rep)

    def test_publish_inject_multiple_cases_and_query_vault(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            vault = td / '项目资料库'
            deliver = td / '交付区'
            deliver.mkdir()
            make_clean_pdf(deliver / '帆布袋.pdf')
            from PIL import Image
            Image.new('RGB',(12,12)).save(deliver/'帆布袋.png')

            (deliver / 'debug.tmp').write_text('tmp', encoding='utf8')

            d1 = make_project('帆布袋')
            sc1 = check_flow.self_check(d1, chosen='A', deliver_dir=deliver, db=self.db)
            fb1 = check_flow.handle_user_check(sc1, verdict='通过', reason='一版即通过')
            rec1 = publish_flow.publish_and_inject(fb1, td / '发布_v01', vault, project_data=d1, selfcheck_data=sc1)

            self.assertEqual(rec1['资料库注入']['案例编号'], 'CASE-001')
            self.assertEqual({f['路径'] for f in rec1['交付文件']}, {'帆布袋.pdf', '帆布袋.png'})
            self.assertTrue((td / '发布_v01' / '最终成果报告.md').is_file())
            self.assertTrue((td / '发布_v01' / '最终成果清单.json').is_file())
            zip_file = Path(rec1['最终交付包']['路径'])
            self.assertTrue(zip_file.is_file())
            with zipfile.ZipFile(zip_file) as z:
                self.assertEqual(set(z.namelist()), {'帆布袋.pdf', '帆布袋.png'})

            # Second approved project gets CASE-002 without overwriting CASE-001
            d2 = make_project('卡套', 交付格式='PDF')
            second=td/'卡套交付区'
            second.mkdir()
            make_clean_pdf(second/'卡套与包装.pdf')
            sc2 = check_flow.self_check(d2, chosen='A', deliver_dir=second, db=self.db)
            fb2 = check_flow.handle_user_check(sc2, verdict='通过', reason='卡套方案通过')
            rec2 = publish_flow.publish_and_inject(fb2, td / '发布_v02', vault, project_data=d2, selfcheck_data=sc2)
            self.assertEqual(rec2['资料库注入']['案例编号'], 'CASE-002')
            self.assertTrue((vault / '资料库索引.json').is_file())
            self.assertTrue((vault / '资料库目录.md').is_file())

            all_cases = publish_flow.query_vault(vault)
            self.assertEqual([c['案例编号'] for c in all_cases], ['CASE-001', 'CASE-002'])
            hits = publish_flow.query_vault(vault, '卡套')
            self.assertEqual([c['案例编号'] for c in hits], ['CASE-002'])

    def test_sync_approved_case_to_external_spec_index(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            vault = td / '项目资料库'
            d = make_project('帆布袋', 交付格式='PDF')
            deliver=td/'交付区'
            deliver.mkdir()
            make_clean_pdf(deliver/'印刷.pdf')
            ctx = {'专业网站来源': [{'模块': 'T4', '网址': 'https://example.org/enamel-pin'}]}
            sc = check_flow.self_check(d, chosen='A', context=ctx, deliver_dir=deliver,db=self.db)
            fb = check_flow.handle_user_check(sc, verdict='通过', reason='打样合格，凹槽 0.25 mm 可行')
            ext_idx = td / '扩展索引.json'
            rec = publish_flow.publish_and_inject(
                fb, td / '发布_帆布袋', vault, project_data=d, selfcheck_data=sc, sync_index_out=ext_idx
            )
            self.assertRegex(rec['资料库注入']['同步规范编号'][0], r'^SPEC-\d{3}$')
            # Re-running Step 06 route on a new 帆布袋 project with synced index now passes directly (S5)
            loaded_idx = route.load_index(ext_idx)
            new_route = route.plan_route(d, chosen='A', custom_index=loaded_idx, db=self.db)
            self.assertEqual(new_route['放行状态'], '直接放行')
            self.assertEqual(new_route['命中门禁'], ['S5'])

    def test_cli_publish_and_vault_query(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            proj = td / '项目.json'
            proj.write_text(json.dumps(make_project('帆布袋'), ensure_ascii=False, indent=2), encoding='utf8')
            deliver = td / '交付区'
            deliver.mkdir()
            make_clean_pdf(deliver / '定稿.pdf')


            sc_dir = td / '自检'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'selfcheck', '--input', str(proj), '--deliver', str(deliver), '--out', str(sc_dir)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            fb_dir = td / '复核通过'
            subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'feedback', '--input', str(sc_dir / '自检与检查单.json'), '--verdict', '通过', '--reason', '正式定稿', '--out', str(fb_dir)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            pub_dir = td / '正式输出'
            vault_dir = td / '资料库'
            sync_idx = td / '同步索引.json'
            p_pub = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'publish', '--input', str(fb_dir / '检查流转.json'), '--project', str(proj),
                 '--selfcheck', str(sc_dir / '自检与检查单.json'), '--out', str(pub_dir),
                 '--vault', str(vault_dir), '--sync-index', str(sync_idx)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            pub_payload = json.loads(p_pub.stdout)
            self.assertEqual(pub_payload['案例编号'], 'CASE-001')
            self.assertRegex(pub_payload['同步规范编号'][0], r'^SPEC-\d{3}$')

            p_q = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'vault', '--vault', str(vault_dir), '--query', '帆布袋'],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            q_payload = json.loads(p_q.stdout)
            self.assertEqual(q_payload['命中数'], 1)
            self.assertEqual(q_payload['案例'][0]['案例编号'], 'CASE-001')


if __name__ == '__main__':
    unittest.main()

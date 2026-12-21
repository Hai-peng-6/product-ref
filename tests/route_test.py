import copy, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
import route, scope


def make_project(product, **params):
    p = {k: {'值': v, '状态': '用户明确', '依据': str(v)} for k, v in dict(产品=product, **params).items()}
    return {
        '项目': f'{product}测试项目',
        '参数': p,
        '选定编号': 'A',
        '方案': [{
            '编号': 'A',
            '名称': '测试方案',
            '立意': '测试立意',
            '构图': '测试构图',
            '工艺': params.get('工艺', '常规四色印刷'),
            '取舍': '测试取舍',
            '验证': '打样核对',
        }],
    }


class RouteCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = scope.library()
        cls.sample = json.loads((SKILL / 'references/方案示例.json').read_text('utf8'))

    def test_s1_unselected(self):
        res = route.plan_route(self.sample, db=self.db)
        self.assertEqual(res['放行状态'], '待处理后放行')
        self.assertIn('S1', res['命中门禁'])
        s1 = next(g for g in res['门禁详情'] if g['编号'] == 'S1')
        self.assertIn('新方案', s1['处理方式'])
        self.assertEqual(s1['备选方案'], ['A', 'B', 'C'])

    def test_s2_conflicts_and_options(self):
        d = make_project('纸雕明信片', 尺寸=[100, 150], 出血='3 mm', 形状='矩形', 工艺='烫金', 工艺线宽='0.2 mm', 最窄刀线='0.5 mm')
        res = route.plan_route(d, chosen='A', db=self.db)
        self.assertIn('S2', res['命中门禁'])
        s2 = next(g for g in res['门禁详情'] if g['编号'] == 'S2')
        items = {x['项目']: x for x in s2['明细']}
        self.assertIn('工艺线宽', items)
        self.assertIn('最窄刀线', items)
        self.assertGreaterEqual(len(items['工艺线宽']['解决选项']), 3)
        self.assertGreaterEqual(len(items['最窄刀线']['解决选项']), 3)

    def test_s3_pending_and_factory_template(self):
        res = route.plan_route(self.sample, chosen='C', db=self.db)
        self.assertNotIn('S1', res['命中门禁'])
        self.assertIn('S3', res['命中门禁'])
        s3 = next(g for g in res['门禁详情'] if g['编号'] == 'S3')
        self.assertTrue(any(x['项目'] == '卡头刀版' for x in s3['明细']))
        self.assertIn('专业网站', s3['处理方式'])

    def test_s4_reindex_library_and_forbid_write_inside_lib(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            lib_copy = td / '设计资源库'
            shutil.copytree(scope.LIB, lib_copy)
            (lib_copy / '新增规范附录.txt').write_text('测试补充规范', encoding='utf8')
            with self.assertRaisesRegex(ValueError, '禁止将索引文件写入设计资源库'):
                route.reindex(lib_dir=lib_copy, out_path=lib_copy / '资源索引.json')
            out_idx = td / '扩展索引.json'
            res = route.reindex(lib_dir=lib_copy, out_path=out_idx)
            self.assertEqual(res['新增编号'], ['LIB-003'])
            saved = json.loads(out_idx.read_text('utf8'))
            lib003 = next(x for x in saved['原件'] if x['编号'] == 'LIB-003')
            self.assertEqual(lib003['文件名'], '新增规范附录.txt')
            self.assertEqual(lib003['状态'], '待复核读图')
            # Verify modified original gets a fresh revision ID
            (lib_copy / '新增规范附录.txt').write_text('修订后补充规范', encoding='utf8')
            out_idx2 = td / '扩展索引_v2.json'
            res2 = route.reindex(lib_dir=lib_copy, index_path=out_idx, out_path=out_idx2)
            self.assertEqual(res2['新增编号'], ['LIB-004'])
            saved2 = json.loads(out_idx2.read_text('utf8'))
            self.assertEqual(next(x for x in saved2['原件'] if x['编号'] == 'LIB-004')['取代编号'], 'LIB-003')

    def test_s4_uncovered_product_reindex_and_recheck(self):
        d = make_project('搪瓷徽章', 尺寸=[40, 40], 形状='圆形', 工艺='烤漆', 交付格式='PDF 和 CDR', 印刷='否')
        before = route.plan_route(d, chosen='A', db=self.db)
        self.assertIn('S4', before['命中门禁'])
        # Invalid URL must be rejected for 专业网站
        with self.assertRaisesRegex(ValueError, '有效网址'):
            route.reindex(spec_entries={
                '品类': '搪瓷徽章', '关键词': ['搪瓷徽章'], '规则要点': '线条 ≥ 0.3 mm',
                '来源类型': '专业网站', '网址': 'not-a-url', '类别': 'T4',
            })
        with tempfile.TemporaryDirectory() as td:
            out_idx = Path(td) / '扩展索引.json'
            res = route.reindex(spec_entries={
                '品类': '搪瓷徽章',
                '关键词': ['搪瓷徽章'],
                '规则要点': '烤漆凹槽线宽 ≥ 0.25 mm，金属隔墙 ≥ 0.3 mm，需附正背面及蝴蝶扣配件图。',
                '来源类型': '专业网站',
                '依据': '中国工艺美术行业烤漆徽章工艺参考',
                '网址': 'https://example.org/enamel-pin-spec',
                '类别': 'T4',
            }, out_path=out_idx)
            self.assertRegex(res['新增编号'][0], r'^SPEC-\d{3}$')
            loaded = route.load_index(out_idx)
            after = route.plan_route(d, chosen='A', custom_index=loaded, db=self.db)
            self.assertNotIn('S4', after['命中门禁'])
            self.assertEqual(after['放行状态'], '直接放行')
            self.assertEqual(after['命中门禁'], ['S5'])
            task_ids = [t['编号'] for t in after['制作任务单']]
            self.assertIn('T4', task_ids)

    def test_s5_direct_pass(self):
        d = make_project('帆布袋', 尺寸=[350, 400], 形状='矩形', 出血='3 mm', 工艺='丝网印刷', 交付格式='PDF 和 CDR')
        res = route.plan_route(d, chosen='A', db=self.db)
        self.assertEqual(res['放行状态'], '直接放行')
        self.assertEqual(res['命中门禁'], ['S5'])

    def test_t1_t2_finished_art_branches(self):
        d = make_project('帆布袋', 尺寸=[350, 400], 形状='矩形', 出血='3 mm', 工艺='四色印刷', 交付格式='PDF 和 CDR')
        # Case 1: no finished art -> T1 + T2 (chain T1 then independent software)
        no_art = route.plan_route(d, chosen='A', context={'有成品图': False}, db=self.db)
        tasks_no = {t['编号']: t for t in no_art['制作任务单']}
        self.assertIn('T1', tasks_no)
        self.assertEqual(tasks_no['T1']['可选出图方式'], list(route.IMAGE_MODES))
        self.assertTrue(any('Photoshop' in s or 'PS' in s for s in tasks_no['T1']['执行步骤']))
        self.assertEqual(tasks_no['T2']['状态'], '无成品图')
        self.assertTrue(any('各对应软件中独立' in s for s in tasks_no['T2']['执行步骤']))
        # Case 2: has finished art -> skip T1, T2 runs directly
        has_art = route.plan_route(d, chosen='A', context={'有成品图': True}, db=self.db)
        tasks_yes = {t['编号']: t for t in has_art['制作任务单']}
        self.assertNotIn('T1', tasks_yes)
        self.assertEqual(tasks_yes['T2']['状态'], '有成品图')

    def test_t3_t4_independent_requirement_and_url_validation(self):
        d = make_project('金属冰箱贴', 材质='锌合金', 工艺='烫金', 工艺线宽='0.3 mm', 包装='无包装', 交付格式='PDF 和 CDR', 印刷='否')
        res_default = route.plan_route(d, chosen='A', context={'T3独立要求': False, 'T4独立要求': False}, db=self.db)
        tasks = {t['编号']: t for t in res_default['制作任务单']}
        self.assertIn('T3', tasks)
        self.assertIn('T4', tasks)
        for tid in ('T3', 'T4'):
            self.assertIn('专业网站', tasks[tid]['校验原则'])
            self.assertIn('网址', tasks[tid]['校验原则'])
            self.assertTrue(any('Wiki' in s and '设计资源库' in s for s in tasks[tid]['执行步骤']))
        res_custom = route.plan_route(d, chosen='A', context={'T3独立要求': '按厂方 0.35 mm 专版标准'}, db=self.db)
        t3_custom = next(t for t in res_custom['制作任务单'] if t['编号'] == 'T3')
        self.assertEqual(t3_custom['状态'], '按用户独立要求制作')
        self.assertTrue(any('0.35 mm' in s for s in t3_custom['执行步骤']))

    def test_t5_modeling_branches(self):
        d = make_project('白模建模', 印刷='否', 建模='是', 交付格式='OBJ')
        # Branch 1: simple model -> Blender OBJ + render, NO PS
        simple = route.plan_route(d, chosen='A', context={'结构圆润或复杂': False, '建模交付要求': '可编辑白模'}, db=self.db)
        tasks_s = {t['编号']: t for t in simple['制作任务单']}
        self.assertNotIn('T1', tasks_s)
        self.assertIn('T5', tasks_s)
        self.assertTrue(tasks_s['T5']['跳过PS'])
        self.assertEqual(tasks_s['T5']['建模交付选项'], list(route.MODEL_DELIVERABLES))
        self.assertFalse(tasks_s['T5']['仅在视图结束'])
        self.assertTrue(any('OBJ' in s and '渲染图' in s for s in tasks_s['T5']['执行步骤']))
        # Branch 2 (06-1): rounded / complex object MUST NOT auto-downgrade to three-views only
        complex_res = route.plan_route(d, chosen='A', context={'结构圆润或复杂': True, '建模交付要求': '可编辑白模', '出图方式': '本地工作流'}, db=self.db)
        t5c = next(t for t in complex_res['制作任务单'] if t['编号'] == 'T5')
        self.assertTrue(t5c['跳过PS'])
        self.assertFalse(t5c['仅在视图结束'])
        self.assertFalse(t5c['生成三视图后不再过问'])
        self.assertIn('Blender', t5c['涉及软件'])
        # Branch 3 (06-1): explicit view-only ends at views
        view_only = route.plan_route(d, chosen='A', context={'结构圆润或复杂': True, '建模交付要求': '正侧背视图'}, db=self.db)
        t5v = next(t for t in view_only['制作任务单'] if t['编号'] == 'T5')
        self.assertTrue(t5v['仅在视图结束'])
        # Branch 4 (06-G): food mold routing integrated in T5
        mold_res = route.plan_route(d, chosen='A', context={'食品制模': True, '工厂收件要求': '仅收母样翻模'}, db=self.db)
        t5m = next(t for t in mold_res['制作任务单'] if t['编号'] == 'T5')
        self.assertEqual(t5m['食品制模分流']['模具类型'], '翻模母样')
        self.assertTrue(t5m['食品制模分流']['跳过去底加壳'])

    def test_t6_packaging_and_t7_toolbox_integration(self):
        d = copy.deepcopy(self.sample)
        res_no_tpl = route.plan_route(d, chosen='C', context={'有包装原版': False}, db=self.db)
        tasks = {t['编号']: t for t in res_no_tpl['制作任务单']}
        self.assertIn('T6', tasks)
        self.assertIn('专业网站', tasks['T6']['状态'])
        self.assertIn('T7', tasks)
        self.assertTrue(any('文创工程工具箱' in s and '预检' in s for s in tasks['T7']['执行步骤']))
        self.assertTrue(any('打包' in s for s in tasks['T7']['执行步骤']))
        res_has_tpl = route.plan_route(d, chosen='C', context={'有包装原版': True}, db=self.db)
        t6_yes = next(t for t in res_has_tpl['制作任务单'] if t['编号'] == 'T6')
        self.assertIn('按原版', t6_yes['状态'])

    def test_cli_route_and_reindex(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            out_dir = td / '执行计划_C'
            proc = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'route', '--input', str(SKILL / 'references/方案示例.json'), '--id', 'C', '--out', str(out_dir)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            self.assertIn(str(out_dir), proc.stdout)
            self.assertTrue((out_dir / '执行计划.json').is_file())
            self.assertTrue((out_dir / '执行计划.md').is_file())
            md = (out_dir / '执行计划.md').read_text('utf8')
            self.assertIn('S3', md)
            self.assertIn('T3', md)
            self.assertIn('T7', md)

            spec_file = td / 'spec.json'
            spec_file.write_text(json.dumps({
                '品类': '流沙亚克力麻将', '关键词': ['流沙麻将', '流沙亚克力'],
                '规则要点': '三层亚克力封油，预留灌油口与 3 mm 密封边。',
                '来源类型': '用户补充', '类别': 'T4',
            }, ensure_ascii=False), encoding='utf8')
            idx_out = td / 'ext_index.json'
            proc2 = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/design.py'),
                 'reindex', '--spec', str(spec_file), '--out', str(idx_out)],
                capture_output=True, text=True, encoding='utf8', check=True,
            )
            payload = json.loads(proc2.stdout)
            self.assertRegex(payload['新增编号'][0], r'^SPEC-\d{3}$')
            self.assertTrue(idx_out.is_file())

    def test_cross_agent_collaboration_declaration(self):
        res = route.plan_route(self.sample, chosen='C', db=self.db)
        self.assertTrue(res['跨Agent协同']['支持协同'])
        self.assertIn('协同', res['跨Agent协同']['说明'])
        md = route.render_markdown(res)
        self.assertIn('跨 Agent 能力协同说明', md)
        for rel in [
            'AGENTS.md',
            'README.md',
            'plugins/product-ref/plugin.json',
            'plugins/product-ref/.codex-plugin/plugin.json',
            'plugins/product-ref/skills/wenchuang-design/SKILL.md',
            'plugins/product-ref/skills/wenchuang-environment/SKILL.md',
        ]:
            txt = (ROOT / rel).read_text('utf8')
            self.assertIn('协同', txt, rel)


if __name__ == '__main__':
    unittest.main()

"""终审退回单回归（2026-12-14）：A1 / A2 / B1 / B2 / C 五个反例转为自动断言，保留对照组。

对照《终审报告.md》：
- P0-1 必须生成的分解图可以漏交 → B1（仅改工艺分层）、B2（双任务只交刀版）必须阻断；
  合法纯工艺项目（已确认任务不含分解图）保留正例。
- P0-2 缺失画稿可以过检 → A1（删除纹样改指测试印刷 PDF）、A2（1×1 纯白 PNG）必须阻断；
  真实纹样对照组（独立文件逐款定位 + 有效图像内容 + 目标尺寸像素 + 纹样对照证据）通过。
- P0-3 模型与必经环节未接完整 → C（三顶点、面引用越界且退化）必须不通过；
  工程/资料/矢量 9 个校验函数须经 self_check 主入口接线，对缺少工程核验、错误模腔、
  尺寸偏差分别给出阻断记录。
"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import production as prod
import check_flow as flow
import route
import engineering as eng
import scope
from check_flow_test import make_clean_project
import production_test as _pt
from production_test import make_pattern_png, make_min_psd

DESIGN_PY = SKILL / 'scripts' / 'design.py'
NINE_FUNCS = ('verify_food_mold_delivery', 'verify_model_delivery', 'verify_real_scale_master',
              'verify_structural_18_3', 'build_delivery_checklist', 'select_tools_after_checklist',
              'load_trusted_vault', 'verify_vectorization_record', 'audit_cdr_reopen')


def _write_cube_obj(path, size=10.0):
    x0, y0, z0, x1, y1, z1 = 0.0, 0.0, 0.0, size, size, size
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(1, 2, 3, 4), (5, 6, 7, 8), (1, 2, 6, 5), (3, 4, 8, 7), (1, 4, 8, 5), (2, 3, 7, 6)]
    lines = ['o cube'] + [f'v {vx} {vy} {vz}' for vx, vy, vz in verts]
    lines += ['f ' + ' '.join(map(str, f)) for f in faces]
    Path(path).write_text('\n'.join(lines) + '\n', encoding='utf8')
    return path


class P0ReviewCases(unittest.TestCase):
    """A1 / A2 / B1 / B2 / C + 对照组，全部走 check_flow.self_check 真实入口。"""

    def setUp(self):
        self._env = _pt.DeliveryCases(methodName='test_valid_die_proof_and_reused_reference')
        self._env.setUp()
        self.addCleanup(self._env.doCleanups)
        self.root = self._env.root
        self.base = self._env.base

    def _env_build(self):
        return self._env._build_full_priority01_env()

    def _audit(self, project, proof_dir, deliver, record):
        (proof_dir / '核验.json').write_text(json.dumps(record, ensure_ascii=False), encoding='utf8')
        return flow.self_check(project, deliver_dir=deliver, proof=proof_dir)

    def test_control_group_passes(self):
        """对照组：双款、双任务（分解图+刀版图）、真实纹样与 D13 证据 → 放行。"""
        d, _, proof_dir, deliver, proof, _, _, _ = self._env_build()
        rep = self._audit(d, proof_dir, deliver, proof)
        self.assertFalse(rep['阻断项'], rep['阻断项'])

    def test_A1_artwork_substituted_by_print_pdf_blocked(self):
        """P0-2 / A1：删除独立纹样、改指现有测试印刷 PDF → 必须阻断。"""
        d, _, proof_dir, deliver, proof, _, _, _ = self._env_build()
        proof['输入锁定']['画面清单'][0]['目标文件'] = 'print.pdf'
        (deliver / 'd13_sku1.png').unlink()
        proof['文件SHA256'] = flow.scan_deliverables(deliver)['文件SHA256']
        rep = self._audit(d, proof_dir, deliver, proof)
        self.assertTrue(rep['阻断项'], 'A1 改指印刷 PDF 应被阻断')
        self.assertIn('D13 画稿', str(rep['阻断项']))

    def test_A2_artwork_one_pixel_white_blocked(self):
        """P0-2 / A2：独立纹样仅为 1×1 纯白 PNG → 必须阻断（有效图像内容与像素需求）。"""
        d, _, proof_dir, deliver, proof, _, _, _ = self._env_build()
        Image.new('RGB', (1, 1), 'white').save(deliver / 'd13_sku1.png')
        proof['文件SHA256'] = flow.scan_deliverables(deliver)['文件SHA256']
        rep = self._audit(d, proof_dir, deliver, proof)
        self.assertTrue(rep['阻断项'], 'A2 1×1 纯白画稿应被阻断')
        self.assertIn('D13 画稿', str(rep['阻断项']))

    def test_A2_artwork_low_resolution_uniform_blocked(self):
        """P0-2 延伸：纯色大图同样不能证明纹样存在。"""
        d, _, proof_dir, deliver, proof, _, _, _ = self._env_build()
        Image.new('RGB', (640, 960), 'royalblue').save(deliver / 'd13_sku1.png')
        proof['文件SHA256'] = flow.scan_deliverables(deliver)['文件SHA256']
        rep = self._audit(d, proof_dir, deliver, proof)
        self.assertTrue(rep['阻断项'], '纯色画稿应被阻断')
        self.assertIn('纯色', str(rep['阻断项']))

    def _layer_record(self, profile, ref, deliver):
        make_min_psd(deliver / 'layer_only.psd', ['CUT_刀线', 'ART_主画面'])
        return {
            '核验模式': '工艺分层',
            '项目摘要': profile['项目摘要'],
            '方案': profile['方案'],
            '原图': ref.name,
            '工艺层': [
                {'图层': 'CUT_刀线', '作用': '模切', '规格': '0.6 mm 闭合'},
                {'图层': 'ART_主画面', '作用': '四色印刷', '规格': 'CMYK 300ppi'},
            ],
            '分层文件': {'PSD': 'layer_only.psd', '保存时间': '2026-12-13T10:20:00+08:00'},
            '复核': {'复核人': '王工', '逐层对图记录': '已核对', '印前套准记录': '已套准', '未决项': []},
            '文件SHA256': flow.scan_deliverables(deliver)['文件SHA256'],
        }

    def test_B1_layer_mode_cannot_waive_required_split(self):
        """P0-1 / B1：任务明确要求分解图，删除生成文件与输入锁定、改报工艺分层 → 必须阻断。"""
        d, _, proof_dir, deliver, _, ref, split, _ = self._env_build()
        alt = {**d, '交付选择': ['分解图', '分层PSD']}
        alt_profile = route.plan_route(alt)['交付要求']
        self.assertIn('分解图', alt_profile['生图任务'])
        split.unlink()
        layer = self._layer_record(alt_profile, ref, deliver)
        rep = self._audit(alt, proof_dir, deliver, layer)
        self.assertTrue(rep['阻断项'], 'B1 工艺分层豁免分解图应被阻断')
        self.assertIn('分解图', str(rep['阻断项']))

    def test_B2_layer_mode_with_only_die_blocked(self):
        """P0-1 / B2：分解图+刀版图双任务中删分解图、只交刀版核验 → 必须阻断。"""
        d, profile, proof_dir, deliver, proof, ref, _, die = self._env_build()
        layer = self._layer_record(profile, ref, deliver)
        layer['输入锁定'] = proof['输入锁定']
        layer['生图'] = {'刀版图': proof['生图']['刀版图']}
        layer['刀版'] = proof['刀版']
        rep = self._audit(d, proof_dir, deliver, layer)
        self.assertTrue(rep['阻断项'], 'B2 双任务只交刀版应被阻断')
        self.assertIn('分解图', str(rep['阻断项']))

    def test_legit_pure_process_layer_project_passes(self):
        """正例保留：已确认任务不含分解图的纯工艺项目 + 独立刀版图 + D13 → 放行。"""
        d, _, proof_dir, deliver, proof, ref, _, die = self._env_build()
        d_layer = {**d, '交付选择': ['刀版图', '分层PSD']}
        layer_profile = route.plan_route(d_layer)['交付要求']
        self.assertNotIn('分解图', layer_profile['生图任务'])
        layer = self._layer_record(layer_profile, ref, deliver)
        layer['输入锁定'] = proof['输入锁定']
        layer['生图'] = {'刀版图': proof['生图']['刀版图']}
        layer['刀版'] = proof['刀版']
        rep = self._audit(d_layer, proof_dir, deliver, layer)
        self.assertFalse(rep['阻断项'], rep['阻断项'])

    def test_C_face_refs_out_of_range_and_degenerate_blocked(self):
        """P0-3 / C：三顶点但 f 999 999 999（越界 + 退化）→ inspect_obj_mesh 不通过。"""
        bad = self.root / 'bad.obj'
        bad.write_text('o mesh\nv 0 0 0\nv 100 0 0\nv 0 50 20\nf 999 999 999\n', encoding='utf8')
        mesh = eng.inspect_obj_mesh(bad, [100, 50, 20], 1)
        self.assertEqual(mesh['状态'], '不通过')
        self.assertGreaterEqual(mesh['越界面引用数'], 1)
        self.assertTrue(any('越界' in i for i in mesh['问题']))

    def test_C_face_refs_blocked_through_self_check_entry(self):
        """P0-3：坏 OBJ 经 T5 工程核验主入口（self_check）给出阻断记录。"""
        project = make_clean_project(product='白模建模', 印刷='否', 建模='是', 交付格式='OBJ', 工艺='三维建模')
        deliver = self.root / 'deliver'
        deliver.mkdir()
        bad = deliver / 'bad.obj'
        bad.write_text('o mesh\nv 0 0 0\nv 100 0 0\nv 0 50 20\nf 999 999 999\n', encoding='utf8')
        proof_dir = self.root / 'proof'
        proof_dir.mkdir()
        record = {
            '工程核验': {'建模': {
                '交付目标': ['可编辑白模'], '约定格式': ['OBJ'], '实际交付类型': ['可编辑白模'],
                '实际交付文件': ['bad.obj'],
                '部件清单': [{'名称': '主体', '尺寸来源': '实测'}],
                '复开核验': {'单位': 'mm', '独立打开完整': True, '实测部件数': 1, '为真实工程实体': True, '存在真实几何起伏': True},
                '网格核验': {'OBJ文件': 'bad.obj', '预期包围盒mm': [100, 50, 20], '预期部件数': 1,
                              '尺寸容差mm': 0.5, '要求闭合': True, '检查自交': True, '最小壁厚mm': 1},
            }},
        }
        rep = self._audit(project, proof_dir, deliver, record)
        self.assertTrue(rep['阻断项'], '坏 OBJ 应经 self_check 阻断')
        self.assertIn('越界', str(rep['阻断项']))


class EngineeringWiringCases(unittest.TestCase):
    """T5 工程核验接线：缺记录 / 错误模腔 / 尺寸偏差分别阻断，合法建模正例放行。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.deliver = self.root / 'deliver'
        self.deliver.mkdir()
        self.proof_dir = self.root / 'proof'
        self.proof_dir.mkdir()
        _write_cube_obj(self.deliver / 'cube.obj')
        self.index = {'专项规范': [{
            '编号': 'SPEC-900', '品类': '滑动标尺', '关键词': ['滑动标尺', '标尺'],
            '来源类型': '已通过案例', '依据': '已通过案例 SPEC-900',
            '规则要点': '按确认目标建立实尺三维模型，独立复开核验毫米实尺、部件数与活动行程',
            '类别': 'T5',
        }]}

    def _project(self, context):
        d = make_clean_project(product='滑动标尺', 印刷='否', 建模='是', 交付格式='OBJ', 工艺='三维建模')
        routed = route.plan_route(d, chosen='A', context=context, custom_index=self.index)
        self.assertIn('T5', {t['编号'] for t in routed['制作任务单']})
        return d

    def _valid_model_record(self, mesh_cfg=None):
        return {'工程核验': {'建模': {
            '交付目标': ['可编辑白模'], '约定格式': ['OBJ'], '实际交付类型': ['可编辑白模'],
            '实际交付文件': ['cube.obj'],
            '部件清单': [{'名称': '立方体', '尺寸来源': '实测'}],
            '复开核验': {'单位': 'mm', '独立打开完整': True, '实测部件数': 1, '为真实工程实体': True, '存在真实几何起伏': True},
            '网格核验': mesh_cfg or {'OBJ文件': 'cube.obj', '预期包围盒mm': [10, 10, 10], '预期部件数': 1,
                                     '尺寸容差mm': 0.5, '要求闭合': True, '检查自交': True, '最小壁厚mm': 9},
        }}}

    def _selfcheck(self, project, record=None, context=None):
        if record is not None:
            (self.proof_dir / '核验.json').write_text(json.dumps(record, ensure_ascii=False), encoding='utf8')
        else:
            (self.proof_dir / '核验.json').unlink(missing_ok=True)
        ctx = context or {'结构圆润或复杂': False, '建模交付要求': '可编辑白模'}
        return flow.self_check(project, chosen='A', deliver_dir=self.deliver, proof=self.proof_dir,
                               context=ctx, custom_index=self.index)

    def test_t5_missing_engineering_record_blocked(self):
        d = self._project({'结构圆润或复杂': False, '建模交付要求': '可编辑白模'})
        rep = self._selfcheck(d, record=None)
        self.assertTrue(rep['阻断项'])
        self.assertIn('工程核验', str(rep['阻断项']))

    def test_t5_valid_model_passes(self):
        d = self._project({'结构圆润或复杂': False, '建模交付要求': '可编辑白模'})
        rep = self._selfcheck(d, record=self._valid_model_record())
        self.assertFalse(rep['阻断项'], rep['阻断项'])

    def test_t5_size_deviation_blocked(self):
        """尺寸偏差：OBJ 实读包围盒与目标不符 → 阻断。"""
        d = self._project({'结构圆润或复杂': False, '建模交付要求': '可编辑白模'})
        rec = self._valid_model_record(mesh_cfg={'OBJ文件': 'cube.obj', '预期包围盒mm': [12, 10, 10], '预期部件数': 1,
                                                 '尺寸容差mm': 0.5, '要求闭合': True, '检查自交': True, '最小壁厚mm': 9})
        rep = self._selfcheck(d, record=rec)
        self.assertTrue(rep['阻断项'])
        self.assertIn('偏差', str(rep['阻断项']))

    def test_t5_unclosed_mesh_blocked(self):
        """闭合要求：缺一面（有边界边）→ 阻断。"""
        d = self._project({'结构圆润或复杂': False, '建模交付要求': '可编辑白模'})
        open_obj = self.deliver / 'open.obj'
        open_obj.write_text(
            'o open\nv 0 0 0\nv 10 0 0\nv 10 10 0\nv 0 10 0\nv 0 0 10\nv 10 0 10\nv 10 10 10\nv 0 10 10\n'
            'f 1 2 3 4\nf 1 2 6 5\nf 3 4 8 7\nf 1 4 8 5\nf 2 3 7 6\n', encoding='utf8')
        rec = self._valid_model_record(mesh_cfg={'OBJ文件': 'open.obj', '预期包围盒mm': [10, 10, 10], '预期部件数': 1,
                                                 '尺寸容差mm': 0.5, '要求闭合': True, '检查自交': True, '最小壁厚mm': 9})
        rep = self._selfcheck(d, record=rec)
        self.assertTrue(rep['阻断项'])
        self.assertIn('未闭合', str(rep['阻断项']))

    def test_t5_wrong_mold_cavity_blocked(self):
        """错误模腔：硬质压制模具缺模腔（空壳）→ 阻断。"""
        ctx = {'食品制模': True, '工厂收件要求': '接收硬质压制模具'}
        d = self._project(ctx)
        mold = {
            '工程核验': {'食品模具': {
                '模具类型': '硬质压制模具',
                '白模验收': {'修复等级': 'L0', '保留原件': True, '已校正实尺与应用缩放': True,
                              '关闭贴图白模对照': True, '当前白模SHA256': 'a' * 64,
                              '用户已确认该版白模': True, '白模确认人': '主创设计师', '用户确认白模SHA256': 'a' * 64},
                '倒扣处理': {'已按退出方向核倒扣': True, '存在倒扣': False,
                              '将模具分瓣当作糕点分件': False, '拆分糕点成型': False, '用户同意拆分糕点': False},
                '模具工程': {'保留完整正形': True, '含模腔': False, '含压头': True, '含定位结构': True,
                              '全行程校验': {st: True for st in eng.PRESS_STAGES}, '设备接口与间隙参数齐备': True},
                '把数字检查写成实物试模通过': False, '声称可投产': False,
                '食品接触材料证明已核实': False, '实物试模通过': False,
            }},
        }
        rep = self._selfcheck(d, record=mold, context=ctx)
        self.assertTrue(rep['阻断项'])
        self.assertIn('模腔', str(rep['阻断项']))

    def test_nine_verifiers_reachable_from_regular_entries(self):
        """P0-3 接线：9 个工程/资料/矢量校验函数在非测试代码中有定义之外的常规调用点。"""
        for name in NINE_FUNCS:
            total = 0
            for f in (ROOT / 'plugins').rglob('*.py'):
                if 'test' in f.name:
                    continue
                total += f.read_text('utf-8-sig', errors='replace').count(name)
            self.assertGreaterEqual(total, 2, f'{name} 只有定义，未见常规入口调用')


class CliWiringCases(unittest.TestCase):
    """design.py 新入口：checklist / select-tools / --vault 经真实 CLI 跑通。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, '-I', '-B', '-X', 'utf8', str(DESIGN_PY), *map(str, args)],
            capture_output=True, text=True, encoding='utf8')

    def test_checklist_and_select_tools_cli(self):
        spec = self.root / 'spec.json'
        spec.write_text(json.dumps({
            '目标阶段': '正式生产', 'confirmed': True, '款号清单': ['蓝款'],
            '清单项': [
                {'款号': '蓝款', '部件': '袋身', '类型': 'D13', '用途': 'D13核心纹样原稿', '状态': '必交',
                 '格式': ['CDR'], '格式关系': '单一', '共享文件ID': 'F-BLUE', '依据': 'LIB-004 第1页'},
                {'款号': '蓝款', '部件': '外盒', '类型': 'D10', '用途': '包装印刷稿', '状态': '必交',
                 '格式': ['CDR', 'PDF'], '格式关系': '任选', '共享文件ID': 'F-BOX', '依据': 'LIB-003 行12'},
            ],
        }, ensure_ascii=False), encoding='utf8')
        cl = self.root / 'cl.json'
        r = self._run('checklist', '--input', spec, '--out', cl)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(cl.read_text('utf8'))
        self.assertTrue(data['已确认'])
        self.assertEqual(data['独立文件计数'], 2)
        tools = self.root / 'tools.json'
        r2 = self._run('select-tools', '--input', cl, '--out', tools, '--tools', 'CorelDRAW,Illustrator,Photoshop')
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(json.loads(tools.read_text('utf8'))['状态'], '已就绪')

    def test_route_with_trusted_vault_cli(self):
        import hashlib, zipfile
        vault = self.root / 'vault'
        (vault / '来源索引').mkdir(parents=True)
        originals = vault / '项目原件'
        originals.mkdir()
        for name, sha in scope.FILES.items():
            src = scope.LIB / name
            dst = originals / name
            if src.is_file():
                dst.write_bytes(src.read_bytes())
            elif name.endswith('.docx'):
                with zipfile.ZipFile(dst, 'w') as z:
                    paras = ''.join(f'<w:p><w:t>测试规范段落{i}</w:t></w:p>' for i in range(84))
                    z.writestr('word/document.xml', f'<w:document xmlns:w="urn:w"><w:body>{paras}</w:body></w:document>')
            else:
                with zipfile.ZipFile(dst, 'w') as z:
                    for i in range(1, 20):
                        z.writestr(f'ppt/slides/slide{i}.xml', f'<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>第{i}页示意</a:t></p:sld>')
        docx_name, pptx_name = list(scope.FILES)[:2]
        idx = {
            'date': '2026-12-14', 'relativeTo': '..',
            'files': [
                {'id': 'LIB-001', 'path': f'项目原件/{docx_name}',
                 'sha256': hashlib.sha256((originals / docx_name).read_bytes()).hexdigest(), 'bytes': (originals / docx_name).stat().st_size},
                {'id': 'LIB-002', 'path': f'项目原件/{pptx_name}',
                 'sha256': hashlib.sha256((originals / pptx_name).read_bytes()).hexdigest(), 'bytes': (originals / pptx_name).stat().st_size},
            ],
            'web': [],
        }
        index_path = vault / '来源索引' / '资料索引.json'
        index_path.write_text(json.dumps(idx, ensure_ascii=False), encoding='utf8')
        project = make_clean_project()
        pj = self.root / '项目.json'
        pj.write_text(json.dumps(project, ensure_ascii=False), encoding='utf8')
        out = self.root / '执行计划'
        r = self._run('route', '--input', pj, '--out', out, '--vault', index_path)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((out / '执行计划.json').is_file())


if __name__ == '__main__':
    unittest.main()

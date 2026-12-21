"""Priority 03 tests: 3D modeling (06), complex food molds (06-G), real-scale master (18-2),
and structural engineering audits (18-3) including 净乐宫, 大坝 two routes, and 滑动标尺 full stroke."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
import engineering as eng


def _write_box_obj(path, boxes):
    """Write a real multi-object OBJ file with exact mm bounding boxes [(name, x0, y0, z0, x1, y1, z1), ...]."""
    lines = []
    v_offset = 1
    for name, x0, y0, z0, x1, y1, z1 in boxes:
        lines.append(f'o {name}')
        verts = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]
        for vx, vy, vz in verts:
            lines.append(f'v {vx} {vy} {vz}')
        faces = [
            (0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
            (2, 3, 7, 6), (0, 3, 7, 4), (1, 2, 6, 5),
        ]
        for a, b, c, d in faces:
            lines.append(f'f {v_offset + a} {v_offset + b} {v_offset + c} {v_offset + d}')
        v_offset += 8
    path.write_text('\n'.join(lines) + '\n', encoding='utf8')
    return path


class EngineeringCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_obj_real_scale_and_general_modeling_06(self):
        # Real multi-object OBJ in mm: 155 x 40 x 4 mm with 2 parts
        obj_ok = _write_box_obj(self.root / 'ruler.obj', [
            ('BaseRuler', 0, 0, 0, 155, 40, 2),
            ('Slider', 20, 10, 2, 45, 30, 4),
        ])
        mesh = eng.inspect_obj_mesh(obj_ok, expected_bbox_mm=[155, 40, 4], expected_parts=2)
        self.assertEqual(mesh['状态'], '通过')
        self.assertEqual(mesh['部件数'], 2)

        # Wrong unit (scaled 0.01x -> meters) and missing part detected
        obj_cm = _write_box_obj(self.root / 'ruler_wrong_unit.obj', [('OnlyBase', 0, 0, 0, 15.5, 4.0, 0.2)])
        mesh_bad = eng.inspect_obj_mesh(obj_cm, expected_bbox_mm=[155, 40, 4], expected_parts=2)
        self.assertEqual(mesh_bad['状态'], '不通过')
        self.assertEqual(len(mesh_bad['问题']), 4)

        # 06-1..06-5 general delivery verification
        base_model = {
            '交付目标': ['可编辑白模', '打样工程模型'],
            '约定格式': ['BLEND', 'STEP'],
            '实际交付类型': ['可编辑白模', '打样工程模型'],
            '实际交付文件': ['master.blend', 'part.step'],
            '部件清单': [
                {'名称': '底尺', '尺寸来源': '厂图'},
                {'名称': '滑块', '尺寸来源': '实测'},
            ],
            '复开核验': {'单位': 'mm', '独立打开完整': True, '实测部件数': 2, '为真实工程实体': True, '存在真实几何起伏': True},
            '活动件核验': {
                '目标行程mm': 100,
                '限位范围mm': [0, 105],
                '滑槽宽mm': 4.2,
                '滑销径mm': 3.8,
                '成品外廓长mm': 155,
                '有效量程mm': 120,
                '全行程采样': [
                    {'位置mm': 0, '最小间隙mm': 0.2, '发生干涉': False},
                    {'位置mm': 52.5, '最小间隙mm': 0.2, '发生干涉': False},
                    {'位置mm': 105, '最小间隙mm': 0.2, '发生干涉': False},
                ],
            },
            '工厂回签': False,
            '实物试样通过': False,
        }
        res = eng.verify_model_delivery(base_model)
        self.assertEqual(res['状态'], '通过')
        self.assertEqual(res['分项验收状态']['数字检查'], '通过')
        self.assertEqual(res['分项验收状态']['实物试样'], '待实物试样')

        for label, mut in (
            ('complex_downgraded_to_views', lambda r: r.update(实际交付类型=['三视图'], 实际交付文件=[])),
            ('unverified_photo_dim_for_prod', lambda r: r['部件清单'][0].update(尺寸来源='从照片推定')),
            ('wrong_unit_cm', lambda r: r['复开核验'].update(单位='cm')),
            ('missing_part_on_reopen', lambda r: r['复开核验'].update(实测部件数=1)),
            ('fake_renamed_step', lambda r: r['复开核验'].update(为真实工程实体=False)),
            ('digital_claimed_as_physical_trial', lambda r: r.update(声称实物合格=True)),
        ):
            with self.subTest(case=label):
                bad = copy.deepcopy(base_model)
                mut(bad)
                self.assertEqual(eng.verify_model_delivery(bad)['状态'], '不通过', label)

    def test_food_mold_routing_06_g_1(self):
        r_master = eng.route_food_mold({'工厂收件要求': '仅收母样翻模', '脱模方式': '柔性剥离'})
        self.assertEqual(r_master['模具类型'], '翻模母样')
        self.assertTrue(r_master['跳过去底加壳'])

        r_soft = eng.route_food_mold({'工厂收件要求': '接收软模阴模', '脱模方式': '柔性剥离'})
        self.assertEqual(r_soft['模具类型'], '硅胶软模')
        self.assertFalse(r_soft['跳过去底加壳'])
        self.assertEqual(len(r_soft['候选工艺路线']), 2)

        r_hard = eng.route_food_mold({'成型方式': '压制', '脱模方式': '刚性单向退出'})
        self.assertEqual(r_hard['模具类型'], '硬质压制模具')

        r_missing = eng.route_food_mold({})
        self.assertEqual(r_missing['状态'], '待确认')
        self.assertEqual(len(r_missing['缺失项']), 3)

        r_conflict = eng.route_food_mold({'工厂收件要求': '仅收母样翻模', '要求交付阴模': True})
        self.assertEqual(r_conflict['状态'], '有冲突')

    def _valid_food_mold_base(self):
        sha = 'a' * 64
        return {
            '模具类型': '硅胶软模',
            '白模验收': {
                '修复等级': 'L2',
                '保留原件': True,
                '已校正实尺与应用缩放': True,
                '关闭贴图白模对照': True,
                '已标红差异并提局部补模方案': True,
                '用户同意局部补模': True,
                '关闭材质后具备真实几何起伏': True,
                '当前白模SHA256': sha,
                '用户已确认该版白模': True,
                '白模确认人': '主创设计师',
                '用户确认白模SHA256': sha,
            },
            '倒扣处理': {
                '已按退出方向核倒扣': True,
                '存在倒扣': True,
                '选用路线': '柔性剥离',
                '前序路线排除理由': {'调整脱模方向': '翘檐四面出挑，单向调整退出角仍存在局部回勾'},
                '涉及改形或简化造型': False,
                '将模具分瓣当作糕点分件': False,
                '拆分糕点成型': False,
            },
            '模具工程': {
                '保留完整正形': True,
                '工艺路线': '去底加壳',
                '外壁自交': False,
                '已实测最薄壁厚': True,
                '最薄壁厚mm': 2.4,
                '模壁闭合': True,
                '进料口畅通': True,
                '多腔排布': False,
                '标注柔性剥离已实测': False,
            },
            '食品接触材料证明已核实': False,
            '实物试模通过': False,
            '声称可投产': False,
        }

    def test_jinglegong_and_dam_food_mold_routes_06_g_2_to_7(self):
        # 1. 净乐宫翘檐 + 瓦片 L2 修复 + 去底加壳正例（试制候选）
        base = self._valid_food_mold_base()
        res_ok = eng.verify_food_mold_delivery(base)
        self.assertEqual(res_ok['状态'], '通过')
        self.assertIn('试制候选', res_ok['生产放行状态'])

        # 2. 净乐宫反例：未经确认削平翘檐、把模具分瓣当糕点分件、L2 关材质无起伏、L2 未经同意改形、L3 层数错误沿用旧版、数字检查充实物试模、缺食品证明声称可投产
        for label, mut in (
            ('unapproved_flatten_eaves', lambda r: r['倒扣处理'].update(选用路线='经用户确认后简化造型', 涉及改形或简化造型=True, 用户明确同意改形=False)),
            ('missing_prior_exclusion_reason', lambda r: r['倒扣处理'].update(前序路线排除理由={})),
            ('mold_split_as_food_split', lambda r: r['倒扣处理'].update(将模具分瓣当作糕点分件=True)),
            ('food_split_without_consent', lambda r: r['倒扣处理'].update(拆分糕点成型=True, 用户同意拆分糕点=False)),
            ('l2_tiles_flat_without_texture', lambda r: r['白模验收'].update(关闭材质后具备真实几何起伏=False)),
            ('l2_unauthorized_edit', lambda r: r['白模验收'].update(用户同意局部补模=False)),
            ('l3_wrong_roof_tiers_blocks_mold', lambda r: r['白模验收'].update(修复等级='L3', 已暂停制模=True, 已提供修正版参考图=True)),
            ('stale_white_model_approval', lambda r: r['白模验收'].update(用户确认白模SHA256='b' * 64)),
            ('digital_as_physical_trial', lambda r: r.update(把数字检查写成实物试模通过=True)),
            ('claim_production_without_gb4806_and_trial', lambda r: r.update(声称可投产=True)),
        ):
            with self.subTest(case=label):
                bad = copy.deepcopy(base)
                mut(bad)
                self.assertEqual(eng.verify_food_mold_delivery(bad)['状态'], '不通过', label)

        # 3. 大坝窄槽双路线：路线1 去底加壳外壁自交必须退回，切换路线2 模坯差集开放型腔并重验后通过
        dam_self_intersect = copy.deepcopy(base)
        dam_self_intersect['模具工程']['外壁自交'] = True
        self.assertEqual(eng.verify_food_mold_delivery(dam_self_intersect)['状态'], '不通过')

        dam_boolean_ok = copy.deepcopy(base)
        dam_boolean_ok['模具工程'] = {'保留完整正形': True, '工艺路线': '模坯差集开放型腔', '外壁自交': False, '布尔后重验型腔开口与倒扣': True}
        self.assertEqual(eng.verify_food_mold_delivery(dam_boolean_ok)['状态'], '通过')
        dam_boolean_unverified = copy.deepcopy(dam_boolean_ok)
        dam_boolean_unverified['模具工程']['布尔后重验型腔开口与倒扣'] = False
        self.assertEqual(eng.verify_food_mold_delivery(dam_boolean_unverified)['状态'], '不通过')

        # 4. 硬质压制模具 (06-G-5): 完整模腔+压头+定位+五阶段通过；只有空壳无压头退回
        hard_ok = copy.deepcopy(base)
        hard_ok['模具类型'] = '硬质压制模具'
        hard_ok['模具工程'] = {
            '保留完整正形': True, '含模腔': True, '含压头': True, '含定位结构': True,
            '套用未验证软模壁厚或预设收缩率': False, '设备接口与间隙参数齐备': True,
            '全行程校验': {st: True for st in eng.PRESS_STAGES},
        }
        self.assertEqual(eng.verify_food_mold_delivery(hard_ok)['状态'], '通过')
        hard_no_plunger = copy.deepcopy(hard_ok)
        hard_no_plunger['模具工程']['含压头'] = False
        self.assertEqual(eng.verify_food_mold_delivery(hard_no_plunger)['状态'], '不通过')

        # 5. 翻模母样 (06-G-6 & 06-G-7): 保留底面且单一补偿通过；母样被去底 / 重复补偿 / 更改补偿未重验退回
        master_ok = copy.deepcopy(base)
        master_ok['模具类型'] = '翻模母样'
        master_ok['模具工程'] = {
            '保留完整正形': True, '执行了去底或加壳': False, '保留原始底面': True,
            '存在重复补偿': False, '补偿责任方': '工厂端负责硅胶收缩补偿',
            '几何闭合': True, '文字朝向已核对': True,
        }
        self.assertEqual(eng.verify_food_mold_delivery(master_ok)['状态'], '通过')
        for label, mut in (
            ('master_bottom_removed', lambda r: r['模具工程'].update(执行了去底或加壳=True, 保留原始底面=False)),
            ('double_compensation', lambda r: r['模具工程'].update(存在重复补偿=True)),
            ('comp_changed_not_rechecked', lambda r: r['模具工程'].update(厂方更改补偿=True, 更改补偿后已重验关联尺寸腔距与视图=False)),
        ):
            with self.subTest(case=label):
                bad = copy.deepcopy(master_ok)
                mut(bad)
                self.assertEqual(eng.verify_food_mold_delivery(bad)['状态'], '不通过', label)

    def test_real_scale_master_18_2_and_five_structural_audits_18_3(self):
        # 18-2 real-scale die master
        m_ok = {
            '来源依据': '已审核厂模',
            '厂方指定必须用原模': True, '已取得原模': True, '替换了原模结构': False,
            '分角色文件': {'纯刀线': 'cut.dxf', '带尺寸审核图': 'dim_review.pdf', '画面套版': 'art_die.ai', '生产出片文件': 'print_out.pdf'},
            '出片含尺寸或说明线': False, '比例1比1核对': True,
        }
        self.assertEqual(eng.verify_real_scale_master(m_ok)['状态'], '通过')
        m_notes_in_prod = {**m_ok, '出片含尺寸或说明线': True}
        self.assertEqual(eng.verify_real_scale_master(m_notes_in_prod)['状态'], '不通过')
        m_ref_prod = {'来源依据': '缺尺寸参考稿', '标明参考稿': True, '请求生产放行': True}
        self.assertEqual(eng.verify_real_scale_master(m_ref_prod)['状态'], '不通过')
        m_ref_only = {'来源依据': '缺尺寸参考稿', '标明参考稿': True, '请求生产放行': False}
        self.assertEqual(eng.verify_real_scale_master(m_ref_only)['允许生产放行'], False)

        # 18-3 书册 (水脉通关文牒)
        book_ok = {'厂方依据': '印厂16P骑马钉模板', '页序连续': True, '保留空白页': True, '单页成品宽mm': 140, '封面展开宽mm': 286, '书脊宽mm': 6, '装订边安全区mm': 8}
        self.assertEqual(eng.verify_structural_18_3('书册', book_ok)['状态'], '通过')
        self.assertEqual(eng.verify_structural_18_3('书册', {**book_ok, '封面展开宽mm': 260})['状态'], '不通过')

        # 18-3 礼盒 (均州乐集: 28 mm 槽装 45 mm 徽章必须阻断)
        box_ok = {
            '厂方依据': '礼盒厂刀模B01', '外径宽mm': 220, '外径高mm': 160, '内径宽mm': 210, '内径高mm': 150, '灰板厚mm': 2.5,
            '含磁铁': True, '磁铁与包边避让核对': True,
            '内衬槽': [{'名称': '徽章槽1', '槽径或宽mm': 46.0, '部件实尺mm': 45.0, '最小间隙mm': 0.5, '槽深mm': 3.0, '部件厚mm': 2.0, '有取件余量或指扣位': True}],
        }
        self.assertEqual(eng.verify_structural_18_3('礼盒', box_ok)['状态'], '通过')
        box_28 = copy.deepcopy(box_ok)
        box_28['内衬槽'][0]['槽径或宽mm'] = 28.0
        self.assertEqual(eng.verify_structural_18_3('礼盒', box_28)['状态'], '不通过')

        # 18-3 亚克力木件
        wood_ok = {'厂方依据': '激光厂实测3.1mm板', '板厚为实测值': True, '实测板厚mm': 3.1, '插槽宽mm': 3.0, '割缝补偿mm': 0.15, '允许配合公差mm': 0.2}
        self.assertEqual(eng.verify_structural_18_3('亚克力木件', wood_ok)['状态'], '通过')
        self.assertEqual(eng.verify_structural_18_3('亚克力木件', {**wood_ok, '板厚为实测值': False})['状态'], '不通过')

        # 18-3 金属件
        metal_ok = {'厂方依据': '五金厂烤漆规范', '金属线宽mm': 0.25, '填色窄处mm': 0.35, '有挂孔': True, '挂孔边距mm': 1.5, '含背磁': True, '背磁位核对': True}
        self.assertEqual(eng.verify_structural_18_3('金属件', metal_ok)['状态'], '通过')
        self.assertEqual(eng.verify_structural_18_3('金属件', {**metal_ok, '金属线宽mm': 0.12})['状态'], '不通过')
        self.assertEqual(eng.verify_structural_18_3('金属件', {**metal_ok, '厂方依据': '', '声称可量产': True})['状态'], '不通过')

        # 18-3 活动件 (南水北调 IP 滑动标尺全行程与 155 mm vs 20 cm 冲突)
        slider_ok = {
            '厂方依据': '滑轨厂实尺公差', '目标行程mm': 100, '限位范围mm': [0, 105],
            '滑槽宽mm': 4.2, '滑销径mm': 3.8, '成品外廓长mm': 155, '有效量程mm': 120,
            '全行程采样': [
                {'位置mm': 0, '最小间隙mm': 0.2, '发生干涉': False},
                {'位置mm': 50, '最小间隙mm': 0.2, '发生干涉': False},
                {'位置mm': 105, '最小间隙mm': 0.2, '发生干涉': False},
            ],
        }
        self.assertEqual(eng.verify_structural_18_3('活动件', slider_ok)['状态'], '通过')
        # 155 mm outer length vs 200 mm (20 cm) scale span conflict -> BLOCKED!
        self.assertEqual(eng.verify_structural_18_3('活动件', {**slider_ok, '有效量程mm': 200})['状态'], '不通过')
        # Mid-stroke jam -> BLOCKED!
        slider_jam = copy.deepcopy(slider_ok)
        slider_jam['全行程采样'][1]['发生干涉'] = True
        self.assertEqual(eng.verify_structural_18_3('活动件', slider_jam)['状态'], '不通过')


if __name__ == '__main__':
    unittest.main()

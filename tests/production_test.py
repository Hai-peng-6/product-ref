import json, struct, subprocess, sys, tempfile, unittest
from pathlib import Path
from PIL import Image, PngImagePlugin
from check_flow_test import make_clean_project,make_pdf,SKILL
import production as prod, check_flow as flow, route, geometry, publish_flow


def make_min_psd(path, layer_names):
    """Build a minimal valid 8-bit RGB PSD with real pixel records and UTF-16-BE luni layer names."""
    w, h = 4, 4
    ch_bytes = struct.pack('>H', 0) + b'\x80' * (w * h)
    recs = bytearray()
    for name in layer_names:
        recs += struct.pack('>iiiiH', 0, 0, h, w, 3)
        for cid in (0, 1, 2):
            recs += struct.pack('>hI', cid, len(ch_bytes))
        pascal = b'L'
        pad_len = (4 - ((1 + len(pascal)) % 4)) % 4
        utf16 = name.encode('utf-16-be')
        luni_body = struct.pack('>I', len(name)) + utf16
        if len(luni_body) % 2:
            luni_body += b'\x00'
        luni_block = b'8BIMluni' + struct.pack('>I', len(luni_body)) + luni_body
        extra = struct.pack('>II', 0, 0) + bytes([len(pascal)]) + pascal + b'\x00' * pad_len + luni_block
        recs += b'8BIMnorm' + struct.pack('>BBBBI', 255, 0, 0, 0, len(extra)) + extra
    layer_info = struct.pack('>h', len(layer_names)) + bytes(recs) + ch_bytes * (3 * len(layer_names))
    if len(layer_info) % 2:
        layer_info += b'\x00'
    lm_section = struct.pack('>I', len(layer_info)) + layer_info + struct.pack('>I', 0)
    header = struct.pack('>4sH6sHIIHH', b'8BPS', 1, b'\x00' * 6, 3, h, w, 8, 3)
    merged = struct.pack('>H', 0) + b'\x80' * (3 * w * h)
    data = header + struct.pack('>I', 0) + struct.pack('>I', 0) + struct.pack('>I', len(lm_section)) + lm_section + merged
    Path(path).write_bytes(data)


def make_pattern_png(path, size=(640, 960)):
    """Draw a real multi-colour pattern image (P0-2 D13 artwork fixture)."""
    from PIL import Image, ImageDraw
    w, h = size
    im = Image.new('RGB', size, 'ivory')
    dr = ImageDraw.Draw(im)
    dr.rectangle([w // 8, h // 8, w * 7 // 8, h * 7 // 8], outline='navy', width=max(3, w // 64))
    dr.ellipse([w // 4, h // 4, w * 3 // 4, h * 3 // 4], outline='crimson', width=max(2, w // 96))
    dr.polygon([(w // 2, h // 10), (w * 3 // 4, h // 3), (w // 2, h * 9 // 20), (w // 4, h // 3)], fill='gold')
    for i in range(9):
        dr.rectangle([w // 6, h // 6 + i * h // 16, w // 6 + w // 12, h // 6 + i * h // 16 + h // 24],
                     fill=('teal' if i % 2 == 0 else 'sienna'))
    im.save(path)
    return path


class DeliveryCases(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.base=self.root/'files'
        self.base.mkdir()
        self.project=make_clean_project(交付格式='PDF')
        make_pdf(self.base/'print.pdf')

    def svg(self,body):
        path=self.base/'cuts.svg'
        path.write_text('<svg width="100mm" height="150mm" viewBox="0 0 100 150"><g id="CUT">'+body+'</g></svg>',encoding='utf8')
        return path

    def test_transforms_and_overlap(self):
        for extra in ['<path transform="translate(10 0)" d="M0 10v-10h-10v10z"/>',
                      '<rect x="5" width="10" height="10"/>',
                      '<path d="M1 1 L7 8 1 8 7 1 Z"/>',
                      '<circle cx="10" cy="5" r="3"/>',
                      '<path d="M1 1 H8 V8 Z M2 3 L4 3"/>']:
            r=flow.inspect_svg(self.svg('<rect width="10" height="10"/>'+extra))
            self.assertEqual(r['状态'],'不通过',(r,extra))

    def test_remove_reversed_duplicate_only(self):
        path=self.svg('<rect width="10" height="10"/><path transform="translate(10 0)" d="M0 10v-10h-10v10z"/><circle cx="5" cy="5" r="1"/>')
        before=path.read_bytes()
        out=self.root/'new.svg'
        self.assertEqual(geometry.clean_cuts(path,out),1)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(flow.inspect_svg(out)['状态'],'通过')
        self.assertIn('circle',out.read_text('utf8'))
        with self.assertRaises(ValueError):
            geometry.clean_cuts(out,self.root/'same.svg')

    def test_cross_layer_and_nested(self):
        path=self.svg('<rect width="50" height="50" rx="4"/><circle cx="10" cy="10" r="3"/></g><g id="CUT_BACK"><rect width="50" height="50" rx="4"/>')
        self.assertEqual(flow.inspect_svg(path)['状态'],'通过')

    def test_vector_round_trip_and_changed_slot(self):
        path=self.svg('<rect width="90" height="50" rx="4"/><path d="M10 20 C22 15 40 30 70 20 L70 24 C40 34 22 19 10 24Z"/>')
        out=self.base/'master.dxf'
        geometry.export_dxf(path,out)
        self.assertFalse(geometry.mismatch(path,out))
        path.write_text(path.read_text().replace('22 15','24 17'))
        self.assertTrue(geometry.mismatch(path,out))
        with self.assertRaises(FileExistsError):
            geometry.export_dxf(path,out)

    def test_old_context_and_selected_extras(self):
        d={**self.project,'交付选择':['刀版图','分解图']}
        ctx={'有无成品图':True,'有无工厂原版':True,'独立要求':{'T4':'按图'}}
        r=route.plan_route(d,context=ctx)
        self.assertEqual(r['制作任务单'][0]['编号'],'T1')
        self.assertEqual(list(r['交付要求']['生图任务']),['分解图','刀版图'])
        self.assertTrue(r['交付要求']['分层PSD'])
        with self.assertRaises(ValueError):
            route.plan_route(d,context={**ctx,'有成品图':False})
        report=flow.self_check(d,deliver_dir=self.base)
        self.assertEqual(report['自检结论'],'不通过')

    def test_formats_and_corrupt_files(self):
        self.assertEqual(prod.requirements('交付PDF、SVG 和 DXF文件'),[{'PDF'},{'SVG'},{'DXF'}])
        self.assertEqual(prod.requirements('分层CDR 或 PDF，另交PSD'),[{'CDR','PDF'},{'PSD'}])
        for ext in ['cdr','pdf','psd','dxf','png','svg']:
            (self.base/('fake.'+ext)).write_bytes(b'placeholder')
        r=flow.scan_deliverables(self.base,expected_formats='PDF、SVG和DXF')
        self.assertEqual(r['正式文件数'],1)
        self.assertEqual(len(r['阻断项']),8)

    def test_no_approval_after_changes(self):
        report=flow.self_check(self.project,deliver_dir=self.base)
        fb=flow.handle_user_check(report,'通过')
        with self.assertRaises(ValueError):
            publish_flow.publish_and_inject(fb,self.root/'out',self.root/'vault',{**self.project,'项目':'另一份'},report)
        (self.base/'extra.txt').write_text('late edit')
        with self.assertRaises(ValueError):
            flow.handle_user_check(report,'通过')
        with self.assertRaises(ValueError):
            publish_flow.publish_and_inject(fb,self.root/'out',self.root/'vault',self.project,report)
        self.assertFalse((self.root/'vault').exists())

    def test_comfy_reference_must_be_connected(self):
        p=self.root/'graph.json'
        graph={'1':{'class_type':'LoadImage'},'2':{'class_type':'SaveImage','inputs':{'images':['3',0]}}}
        p.write_text(json.dumps(graph))
        with self.assertRaises(ValueError):
            prod.check_workflow(p)
        graph['3']={'class_type':'VAEEncode','inputs':{'pixels':['1',0]}}
        p.write_text(json.dumps(graph))
        prod.check_workflow(p)

    def test_comfy_selected_branch_only(self):
        p=self.root/'graph.json'
        graph={'1':{'class_type':'LoadImage','inputs':{'image':'ref.png'}},
               '2':{'class_type':'SaveImage','inputs':{'images':['3',0]}},
               '3':{'class_type':'EmptyImage','inputs':{}},
               '4':{'class_type':'SaveImage','inputs':{'images':['1',0]}}}
        p.write_text(json.dumps(graph))
        with self.assertRaisesRegex(ValueError,'输出节点'):
            prod.check_workflow(p)
        prod.check_workflow(p,'4')
        prod.check_workflow(p,4)
        for selected in ('2','1','missing',False,{},[]):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                prod.check_workflow(p,selected)

    def test_comfy_prefix_and_invalid_links_are_not_images(self):
        p=self.root/'graph.json'
        inputs={'filename_prefix':['1',0]}
        graph={'1':{'class_type':'LoadImage'},
               '2':{'class_type':'SaveImage','inputs':inputs},
               '3':{'class_type':'EmptyImage','inputs':{}},
               '4':{'class_type':'Loop','inputs':{'pixels':['4',0]}}}
        for link in (['3',0],['4',0],['1',True],['1',-1],['2',0],None,'1'):
            inputs['images']=link
            p.write_text(json.dumps(graph))
            with self.subTest(link=link), self.assertRaises(ValueError):
                prod.check_workflow(p)

    def _make_lock(self, skus=('SKU-01',), parts=None, arts=None):
        skus = list(skus)
        if parts is None:
            parts = [
                {'编号': 'P01', '款号': skus[0], '名称': '主体底片', '数量': 1, '可见状态': '可见', '结构说明': '主体结构件', '是否背景道具': False},
                {'编号': 'P02', '款号': skus[-1], '名称': '装饰滑块', '数量': 1, '可见状态': '可见', '结构说明': '可动插接件', '是否背景道具': False},
            ]
        if arts is None:
            arts = [
                {'编号': f'D13-{i+1:02d}', '款号': sku, '部件': '正面主图', '面别': '正面', '名称': f'{sku}独立纹样',
                 '可见状态': '可见', '交付形式': '独立文件', '目标文件': 'product.png', '定位图层': '',
                 '目标尺寸mm': [100, 150], '对照记录': '已对照原图逐点核实轮廓、纹样与配色一致', '人工复核记录': None}
                for i, sku in enumerate(skus)
            ]
        return {
            '款号清单': skus,
            '分层等级': 'L2',
            '等级调整理由': '',
            'L2依据': [{
                '对象': '主体与独立纹样',
                '处理方式': '分开',
                '理由': '按实体部件与可编辑主画面分层以便独立取用与工艺分版',
                '来源定位': 'LIB-001 文件格式第1段；LIB-004 第1页',
                '依据性质': '原文明确要求',
                '验证动作': '关闭参考底图逐件单显与替换测试',
            }],
            '零件清单': parts,
            '画面清单': arts,
            '禁止变化项': ['主体轮廓', '核心纹样', '文字方向'],
            '推定区域': [],
        }

    def _make_consistency(self, out_sha, sku_count=1, part_count=2, confirm_time='2026-12-13T10:05:00+08:00'):
        dims = getattr(prod, 'CONSISTENCY_DIMS', ('款数', '件数', '轮廓', '纹样', '颜色材质', '文字方向', '比例', '装配关系'))
        return {
            '实测款数': sku_count,
            '实测件数': part_count,
            '核对维度': {dim: {'结论': '通过', '说明': f'{dim}已对照原图核实一致'} for dim in dims},
            '差异清单': [],
            '用户已确认': True,
            '确认人': '项目负责人',
            '确认时间': confirm_time,
            '确认目标SHA256': out_sha,
        }

    def _make_die_preview(self):
        return {
            '无透视白底': True,
            '已标注要素': ['外切', '内孔', '折压', '出血', '方向'],
            '层序与折叠装配核对': '外切与折痕对齐，插舌避让无干涉',
            '仅作预览非尺寸来源': True,
        }

    def _make_ps_editability(self):
        return {
            '关闭参考底图完整': True,
            '无底图垫底掩盖': True,
            '元素替换验证': {'目标': '主体底片纹样', '结论': '通过', '说明': '副本替换纹样无旧图残留'},
            '单显移动验证': {'目标': '装饰滑块', '结论': '通过', '说明': '单独隐藏与移动复原无连带残边'},
            '产品抠图与D13分别验收': True,
            '验收说明': '产品实体分件与 D13 平面纹样已分开验收',
        }

    def test_ps_input_and_nonoverlapping_regions(self):
        ref=self.root/'ref.png'
        split=self.root/'split.png'
        Image.new('RGB',(64,64),'red').save(ref)
        Image.new('RGB',(64,64),'blue').save(split)
        item={'任务号':'test','工具':'test','支持参考图':True,'完成时间':'2026-12-01T00:01:00+08:00',
              '图片':split.name,'输入原图SHA256':prod.sha(ref),'输出SHA256':prod.sha(split),
              '一致性核验':self._make_consistency(prod.sha(split),1,2,'2026-12-01T00:05:00+08:00')}
        rows=[{'清单编号':'P01','图层':'A','区域px':[0,0,30,30]},{'清单编号':'P02','图层':'B','区域px':[31,0,60,30]}]
        data={'原图':ref.name,'输入锁定':self._make_lock(),'生图':{'分解图':item},'PS':{'图层映射':rows}}
        p=self.root/'record.json'
        p.write_text(json.dumps(data,ensure_ascii=False))
        prod.split_script(p,self.root/'ps.jsx')
        self.assertNotIn('/*INPUT*/',(self.root/'ps.jsx').read_text('utf8'))
        self.check_comfy_branches(item,p,data,lambda: prod.split_script(p,self.root/'branch.jsx'))
        rows[1]['区域px'][0]=28
        p.write_text(json.dumps(data,ensure_ascii=False))
        with self.assertRaises(ValueError):
            prod.split_script(p,self.root/'bad.jsx')

    def check_comfy_branches(self,job,p,data,run):
        original=job.copy()
        ref_path=self.root/data['原图']
        out_path=self.root/job['图片']
        other_out=self.root/'branch2_unused.png'
        Image.new('RGB',(32,32),'green').save(other_out)
        graph={'1':{'class_type':'LoadImage','inputs':{'image':ref_path.name}},
               '2':{'class_type':'SaveImage','inputs':{'images':['3',0]}},
               '3':{'class_type':'EmptyImage','inputs':{}},
               '4':{'class_type':'SaveImage','inputs':{'images':['1',0]}}}
        (self.root/'graph.json').write_text(json.dumps(graph))
        pid=job['任务号'] or 'prompt-branch-test'
        hist={pid:{
            'prompt':[1,pid,graph,{},['2','4']],
            'inputs':{'1':{'image':ref_path.name,'subfolder':'','type':'input','sha256':prod.sha(ref_path),'bytes':ref_path.stat().st_size}},
            'outputs':{
                '2':{'images':[{'filename':other_out.name,'subfolder':'','type':'output','sha256':prod.sha(other_out),'bytes':other_out.stat().st_size}]},
                '4':{'images':[{'filename':out_path.name,'subfolder':'','type':'output','sha256':prod.sha(out_path),'bytes':out_path.stat().st_size}]},
            },
            'status':{'status_str':'success','completed':True,'messages':[]},
        }}
        (self.root/'history.json').write_text(json.dumps(hist))
        job.update(工具='ComfyUI',任务号=pid,工作流='graph.json',输出节点='4',运行记录='')
        p.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'运行记录'):
            run()
        self.assertFalse((self.root/'branch.jsx').exists())
        job['运行记录']='history.json'
        for node in ('','2'):
            job['输出节点']=node
            p.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'ComfyUI'):
                run()
            self.assertFalse((self.root/'branch.jsx').exists())
        job['输出节点']='4'
        p.write_text(json.dumps(data))
        run()
        job.clear()
        job.update(original)
        p.write_text(json.dumps(data))

    def test_badge_fit_and_ruler_marks(self):
        d=make_clean_project(交付格式='PDF、SVG',分件尺寸='徽章 Ø45×2.0 mm（×3）',包装='内衬')
        self.svg('<g id="CUT_EVA"><circle cx="50" cy="50" r="14"/></g>')
        report=flow.self_check(d,deliver_dir=self.base,context={'刻度跨度mm':150})
        errors=str(report['阻断项'])
        self.assertIn('151 条',errors)
        self.assertIn('28.0',errors)

    def test_valid_die_proof_and_reused_reference(self):
        d={**self.project,'交付选择':['刀版图']}
        profile=route.plan_route(d)['交付要求']
        proof=prod.template(profile)
        ref=self.root/'ref.png'
        die=self.root/'die.png'
        Image.new('RGB',(64,64),'white').save(ref)
        Image.new('RGB',(64,64),'black').save(die)
        self.svg('<rect width="80" height="80"/>')
        make_pattern_png(self.base / 'product.png')
        proof['原图']=ref.name
        proof['输入锁定']=self._make_lock()
        job=proof['生图']['刀版图']
        job.update(图片=die.name,输入原图SHA256=prod.sha(ref),输出SHA256=prod.sha(die),工具='test',任务号='fixture',
                   完成时间='2026-12-01T00:01:00+08:00',
                   一致性核验=self._make_consistency(prod.sha(die),1,2,'2026-12-01T00:05:00+08:00'))
        proof['刀版'].update(依据类型='厂模',刀版图SHA256=prod.sha(die),依据='厂模图纸校准',矢量文件=['cuts.svg'],预览核对=self._make_die_preview())
        proof['复核']={k:('张工复核通过' if k!='未决项' else []) for k in proof['复核']}
        proof['文件SHA256']=flow.scan_deliverables(self.base)['文件SHA256']
        p=self.root/'核验.json'
        p.write_text(json.dumps(proof,ensure_ascii=False))
        r=flow.self_check(d,deliver_dir=self.base,proof=self.root)
        self.assertFalse(r['阻断项'],r['阻断项'])
        manifest=flow.scan_deliverables(self.base)
        self.check_comfy_branches(job,p,proof,lambda: prod.verify_proof(self.root,profile,manifest))
        job.update(图片=ref.name,输出SHA256=prod.sha(ref))
        p.write_text(json.dumps(proof,ensure_ascii=False))
        self.assertTrue(flow.self_check(d,deliver_dir=self.base,proof=self.root)['阻断项'])

    def test_comfy_zero_weight_and_bypass_chains(self):
        p = self.root / 'wf.json'

        def check(graph, ok, selected=None):
            p.write_text(json.dumps(graph), encoding='utf8')
            if ok:
                res = prod.check_workflow(p, selected)
                if isinstance(res, dict):
                    self.assertIn('1', res['有效加载节点'])
            else:
                with self.assertRaisesRegex(ValueError, 'ComfyUI'):
                    prod.check_workflow(p, selected)

        # 1. ControlNet zero/negative strength & empty step window vs valid strength
        cn_base = {
            '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
            '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'box'}},
            '3': {'class_type': 'ControlNetApplyAdvanced', 'inputs': {
                'positive': ['2', 0], 'negative': ['2', 0], 'image': ['1', 0],
                'strength': 0.8, 'start_percent': 0.0, 'end_percent': 0.8,
            }},
            '4': {'class_type': 'EmptyLatentImage', 'inputs': {'width': 512, 'height': 512}},
            '5': {'class_type': 'KSampler', 'inputs': {'positive': ['3', 0], 'negative': ['2', 0], 'latent_image': ['4', 0], 'denoise': 1.0}},
            '6': {'class_type': 'VAEDecode', 'inputs': {'samples': ['5', 0]}},
            '7': {'class_type': 'SaveImage', 'inputs': {'images': ['6', 0]}},
        }
        check(cn_base, True)
        for bad_cn in (
            {'strength': 0},
            {'strength': -0.2},
            {'start_percent': 0.5, 'end_percent': 0.5},
            {'start_percent': 0.8, 'end_percent': 0.3},
            {'enabled': False},
            {'bypass': True},
            {'mute': True},
        ):
            g = json.loads(json.dumps(cn_base))
            g['3']['inputs'].update(bad_cn)
            with self.subTest(bad_cn=bad_cn):
                check(g, False)

        # Negative-only slot from ControlNetApplyAdvanced or KSampler.negative
        g_neg = json.loads(json.dumps(cn_base))
        g_neg['5']['inputs']['positive'] = ['2', 0]
        g_neg['5']['inputs']['negative'] = ['3', 1]
        with self.subTest(case='negative_slot_only'):
            check(g_neg, False)

        # 2. IPAdapter / StyleModelApply / unCLIPConditioning / ConditioningZeroOut / ConditioningAverage
        for ctype, field, zero_v, good_v in (
            ('IPAdapterAdvanced', 'weight', 0.0, 0.7),
            ('StyleModelApply', 'strength', 0, 1.0),
            ('unCLIPConditioning', 'strength', 0.0, 0.9),
            ('ConditioningSetAreaStrength', 'strength', 0.0, 0.5),
        ):
            g = {
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': ctype, 'inputs': {'image': ['1', 0], field: zero_v}},
                '3': {'class_type': 'SaveImage', 'inputs': {'images': ['2', 0]}},
            }
            with self.subTest(ctype=ctype, zero=True):
                check(g, False)
            g['2']['inputs'][field] = good_v
            with self.subTest(ctype=ctype, zero=False):
                check(g, True)

        with self.subTest(case='conditioning_zero_out'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['1', 0]}},
                '3': {'class_type': 'SaveImage', 'inputs': {'images': ['2', 0]}},
            }, False)

        with self.subTest(case='conditioning_average_zero'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'plain'}},
                '3': {'class_type': 'ConditioningAverage', 'inputs': {'conditioning_to': ['1', 0], 'conditioning_from': ['2', 0], 'conditioning_to_strength': 0.0}},
                '4': {'class_type': 'SaveImage', 'inputs': {'images': ['3', 0]}},
            }, False)

        # 3. ImageBlend & LatentBlend opposite polarity zero-weight traps
        with self.subTest(case='image_blend_factor_0'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'EmptyImage', 'inputs': {}},
                '3': {'class_type': 'ImageBlend', 'inputs': {'image1': ['2', 0], 'image2': ['1', 0], 'blend_factor': 0.0, 'blend_mode': 'normal'}},
                '4': {'class_type': 'SaveImage', 'inputs': {'images': ['3', 0]}},
            }, False)
        with self.subTest(case='image_blend_factor_1'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'EmptyImage', 'inputs': {}},
                '3': {'class_type': 'ImageBlend', 'inputs': {'image1': ['1', 0], 'image2': ['2', 0], 'blend_factor': 1.0, 'blend_mode': 'normal'}},
                '4': {'class_type': 'SaveImage', 'inputs': {'images': ['3', 0]}},
            }, False)
        with self.subTest(case='latent_blend_factor_0'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['1', 0]}},
                '3': {'class_type': 'EmptyLatentImage', 'inputs': {}},
                '4': {'class_type': 'LatentBlend', 'inputs': {'samples1': ['2', 0], 'samples2': ['3', 0], 'blend_factor': 0.0}},
                '5': {'class_type': 'VAEDecode', 'inputs': {'samples': ['4', 0]}},
                '6': {'class_type': 'SaveImage', 'inputs': {'images': ['5', 0]}},
            }, False)

        # 4. Plain VAEEncode + KSampler(denoise=1.0) bypass vs denoise=0.65 vs Inpaint vs ReferenceLatent
        img2img = {
            '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
            '2': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['1', 0]}},
            '3': {'class_type': 'KSampler', 'inputs': {'latent_image': ['2', 0], 'denoise': 1.0}},
            '4': {'class_type': 'VAEDecode', 'inputs': {'samples': ['3', 0]}},
            '5': {'class_type': 'SaveImage', 'inputs': {'images': ['4', 0]}},
        }
        with self.subTest(case='plain_vae_encode_denoise_1'):
            check(img2img, False)
        img2img['3']['inputs']['denoise'] = 0.65
        check(img2img, True)

        inpaint = json.loads(json.dumps(img2img))
        inpaint['2']['class_type'] = 'VAEEncodeForInpaint'
        inpaint['3']['inputs']['denoise'] = 1.0
        check(inpaint, True)

        kontext = {
            '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
            '2': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['1', 0]}},
            '3': {'class_type': 'ReferenceLatent', 'inputs': {'conditioning': ['6', 0], 'latent': ['2', 0]}},
            '4': {'class_type': 'KSampler', 'inputs': {'positive': ['3', 0], 'latent_image': ['2', 0], 'denoise': 1.0}},
            '5': {'class_type': 'VAEDecode', 'inputs': {'samples': ['4', 0]}},
            '6': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'exploded'}},
            '7': {'class_type': 'SaveImage', 'inputs': {'images': ['5', 0]}},
        }
        check(kontext, True)

        # 5. Dimension-only, MASK-slot-only, Switch & Batch-slice bypasses
        with self.subTest(case='get_image_size_empty_latent_bypass'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'GetImageSize', 'inputs': {'image': ['1', 0]}},
                '3': {'class_type': 'EmptyLatentImage', 'inputs': {'width': ['2', 0], 'height': ['2', 1]}},
                '4': {'class_type': 'VAEDecode', 'inputs': {'samples': ['3', 0]}},
                '5': {'class_type': 'SaveImage', 'inputs': {'images': ['4', 0]}},
            }, False)
        with self.subTest(case='mask_slot_only_bypass'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'MaskToImage', 'inputs': {'mask': ['1', 1]}},
                '3': {'class_type': 'SaveImage', 'inputs': {'images': ['2', 0]}},
            }, False)
        with self.subTest(case='switch_boolean_false_bypass'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'EmptyImage', 'inputs': {}},
                '3': {'class_type': 'ImageSwitch', 'inputs': {'on_true': ['1', 0], 'on_false': ['2', 0], 'boolean': False}},
                '4': {'class_type': 'SaveImage', 'inputs': {'images': ['3', 0]}},
            }, False)
        with self.subTest(case='batch_slice_excludes_ref'):
            check({
                '1': {'class_type': 'LoadImage', 'inputs': {'image': 'ref.png'}},
                '2': {'class_type': 'EmptyImage', 'inputs': {}},
                '3': {'class_type': 'ImageBatch', 'inputs': {'image1': ['2', 0], 'image2': ['1', 0]}},
                '4': {'class_type': 'ImageFromBatch', 'inputs': {'image': ['3', 0], 'batch_index': 0, 'length': 1}},
                '5': {'class_type': 'SaveImage', 'inputs': {'images': ['4', 0]}},
            }, False)

    def _make_comfy_fixture(self):
        comfy = self.root / 'comfy_mock'
        (comfy / 'input' / 'sub').mkdir(parents=True)
        (comfy / 'output').mkdir(parents=True)
        proof_dir = self.root / 'proof'
        proof_dir.mkdir(exist_ok=True)

        ref = proof_dir / 'ref.png'
        Image.new('RGB', (64, 64), 'navy').save(ref)
        (comfy / 'input' / 'sub' / 'ref.png').write_bytes(ref.read_bytes())

        other_in = comfy / 'input' / 'other.png'
        Image.new('RGB', (64, 64), 'yellow').save(other_in)

        wf = {
            '1': {'class_type': 'LoadImage', 'inputs': {'image': 'sub/ref.png [input]'}},
            '2': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['1', 0]}},
            '3': {'class_type': 'KSampler', 'inputs': {'latent_image': ['2', 0], 'denoise': 0.6}},
            '4': {'class_type': 'VAEDecode', 'inputs': {'samples': ['3', 0]}},
            '5': {'class_type': 'EmptyImage', 'inputs': {'width': 64, 'height': 64}},
            '6': {'class_type': 'SaveImage', 'inputs': {'images': ['5', 0], 'filename_prefix': 'preview_no_ref'}},
            '9': {'class_type': 'SaveImage', 'inputs': {'images': ['4', 0], 'filename_prefix': 'die_batch'}},
        }

        meta = PngImagePlugin.PngInfo()
        meta.add_text('prompt', json.dumps(wf))
        b6 = comfy / 'output' / 'preview_no_ref_00001_.png'
        Image.new('RGB', (64, 64), 'gray').save(b6, pnginfo=meta)
        b9_0 = comfy / 'output' / 'die_batch_00001_.png'
        Image.new('RGB', (64, 64), 'teal').save(b9_0, pnginfo=meta)
        b9_1 = comfy / 'output' / 'die_batch_00002_.png'
        Image.new('RGB', (64, 64), 'purple').save(b9_1, pnginfo=meta)

        pid = '2f8b9a10-1234-4abc-8def-001122334455'
        raw_history = {
            pid: {
                'prompt': [
                    7,
                    pid,
                    wf,
                    {'client_id': 'secret-client-token', 'user_dir': r'C:\Users\secret_user\ComfyUI', 'create_time': 1765620000000},
                    ['6', '9'],
                ],
                'outputs': {
                    '6': {'images': [{'filename': b6.name, 'subfolder': '', 'type': 'output'}]},
                    '9': {'images': [
                        {'filename': b9_0.name, 'subfolder': '', 'type': 'output'},
                        {'filename': b9_1.name, 'subfolder': '', 'type': 'output'},
                    ]},
                },
                'status': {
                    'status_str': 'success',
                    'completed': True,
                    'messages': [['execution_success', {'prompt_id': pid, 'timestamp': 1765620005000, 'local_path': r'C:\Users\secret_user'}]],
                },
            },
            'unrelated-prompt-999': {
                'prompt': [8, 'unrelated-prompt-999', wf, {}, ['9']],
                'outputs': {},
                'status': {'status_str': 'success', 'completed': True, 'messages': []},
            },
        }
        return comfy, proof_dir, ref, other_in, wf, pid, raw_history, b6, b9_0, b9_1

    def test_comfy_16_1b_desensitized_record_and_cli(self):
        comfy, proof_dir, ref, _, wf, pid, raw_history, _, _, b9_1 = self._make_comfy_fixture()
        raw_hist_file = self.root / 'raw_history.json'
        raw_hist_file.write_text(json.dumps(raw_history), encoding='utf8')
        rec_out = proof_dir / 'die_record.json'

        # Reject non-loopback server URLs to guarantee zero external data leak
        with self.assertRaisesRegex(ValueError, '本机回环'):
            prod.build_comfy_record(None, pid, server_url='https://evil.example.com:8188')

        # Run CLI comfy-record and verify desensitization
        cmd = [
            sys.executable, '-I', '-B', '-X', 'utf8',
            str(SKILL / 'scripts/design.py'), 'comfy-record',
            '--id', pid, '--input', str(raw_hist_file),
            '--comfy-root', str(comfy), '--out', str(rec_out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf8')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rec_text = rec_out.read_text('utf8')
        self.assertNotIn('secret-client-token', rec_text)
        self.assertNotIn('secret_user', rec_text)
        self.assertNotIn('unrelated-prompt-999', rec_text)

        # Wire into die-line self_check and PS split_script
        die_img = proof_dir / b9_1.name
        die_img.write_bytes(b9_1.read_bytes())
        (proof_dir / 'wf.json').write_text(json.dumps(wf), encoding='utf8')
        self.svg('<rect width="80" height="80"/>')
        make_pattern_png(self.base / 'product.png')

        d = {**self.project, '交付选择': ['刀版图']}
        profile = route.plan_route(d)['交付要求']
        proof = prod.template(profile)
        proof['原图'] = ref.name
        proof['输入锁定'] = self._make_lock()
        job = proof['生图']['刀版图']
        job.update(
            图片=die_img.name, 工具='ComfyUI', 任务号=pid, 工作流='wf.json',
            运行记录='die_record.json', 输出节点='9', 输出序号=1,
            完成时间='2026-12-13T10:00:00+08:00',
            输入原图SHA256=prod.sha(ref), 输出SHA256=prod.sha(die_img),
            一致性核验=self._make_consistency(prod.sha(die_img), 1, 2, '2026-12-13T10:05:00+08:00'),
        )
        proof['刀版'].update(依据类型='厂模', 刀版图SHA256=prod.sha(die_img), 依据='厂模校准', 矢量文件=['cuts.svg'], 预览核对=self._make_die_preview())
        proof['复核'] = {k: ('已逐件人工核对' if k != '未决项' else []) for k in proof['复核']}
        proof['文件SHA256'] = flow.scan_deliverables(self.base)['文件SHA256']
        (proof_dir / '核验.json').write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')

        rep = flow.self_check(d, deliver_dir=self.base, proof=proof_dir)
        self.assertFalse(rep['阻断项'], rep['阻断项'])
        ev = rep['交付文件预检']['制作核验']['执行与视觉核验']['刀版图']
        self.assertTrue(ev['真实执行已验证'])
        self.assertFalse(ev['视觉一致已证明'])
        self.assertEqual(ev['输出节点'], '9')
        self.assertEqual(ev['输出序号'], 1)
        self.assertEqual(ev['命中参考加载节点'], ['1'])

    def test_comfy_16_1b_counterexamples_block_both_entrances(self):
        comfy, proof_dir, ref, other_in, wf, pid, _, b6, b9_0, b9_1 = self._make_comfy_fixture()
        valid_rec = {
            pid: {
                'prompt': [7, pid, wf, {'create_time': 1765620000000}, ['6', '9']],
                'inputs': {
                    '1': {'image': 'ref.png', 'subfolder': 'sub', 'type': 'input', 'sha256': prod.sha(ref), 'bytes': ref.stat().st_size},
                },
                'outputs': {
                    '6': {'images': [{'filename': b6.name, 'subfolder': '', 'type': 'output', 'sha256': prod.sha(b6), 'bytes': b6.stat().st_size}]},
                    '9': {'images': [
                        {'filename': b9_0.name, 'subfolder': '', 'type': 'output', 'sha256': prod.sha(b9_0), 'bytes': b9_0.stat().st_size},
                        {'filename': b9_1.name, 'subfolder': '', 'type': 'output', 'sha256': prod.sha(b9_1), 'bytes': b9_1.stat().st_size},
                    ]},
                },
                'status': {'status_str': 'success', 'completed': True, 'messages': []},
            }
        }
        die_img = proof_dir / b9_1.name
        die_img.write_bytes(b9_1.read_bytes())
        wf_path = proof_dir / 'wf.json'
        wf_path.write_text(json.dumps(wf), encoding='utf8')
        rec_path = proof_dir / 'rec.json'
        rec_path.write_text(json.dumps(valid_rec), encoding='utf8')

        self.svg('<rect width="80" height="80"/>')
        make_pattern_png(self.base / 'product.png')
        d = {**self.project, '交付选择': ['刀版图']}
        profile = route.plan_route(d)['交付要求']
        base_proof = prod.template(profile)
        base_proof['原图'] = ref.name
        base_proof['输入锁定'] = self._make_lock()
        base_proof['生图']['刀版图'].update(
            图片=die_img.name, 工具='ComfyUI', 任务号=pid, 工作流='wf.json',
            运行记录='rec.json', 输出节点='9', 输出序号=1,
            完成时间='2026-12-13T10:00:00+08:00',
            输入原图SHA256=prod.sha(ref), 输出SHA256=prod.sha(die_img),
            一致性核验=self._make_consistency(prod.sha(die_img), 1, 2, '2026-12-13T10:05:00+08:00'),
        )
        base_proof['刀版'].update(依据类型='厂模', 刀版图SHA256=prod.sha(die_img), 依据='厂模校准', 矢量文件=['cuts.svg'], 预览核对=self._make_die_preview())
        base_proof['复核'] = {k: ('张工已核对' if k != '未决项' else []) for k in base_proof['复核']}
        base_proof['文件SHA256'] = flow.scan_deliverables(self.base)['文件SHA256']

        def assert_blocked(mutator, label, expected_kw=''):
            with self.subTest(case=label):
                p_copy = json.loads(json.dumps(base_proof))
                r_copy = json.loads(json.dumps(valid_rec))
                w_copy = json.loads(json.dumps(wf))
                die_img.write_bytes(b9_1.read_bytes())
                mutator(p_copy, r_copy, w_copy)
                wf_path.write_text(json.dumps(w_copy), encoding='utf8')
                rec_path.write_text(json.dumps(r_copy), encoding='utf8')
                proof_json = proof_dir / '核验.json'
                proof_json.write_text(json.dumps(p_copy, ensure_ascii=False), encoding='utf8')

                # Entrance 1: self_check / verify_proof
                rep = flow.self_check(d, deliver_dir=self.base, proof=proof_dir)
                self.assertTrue(rep['阻断项'], f'{label} should block self_check')
                if '生图核验状态' in rep['交付文件预检']:
                    self.assertFalse(rep['交付文件预检']['生图核验状态']['真实执行已验证'], label)
                if expected_kw:
                    self.assertIn(expected_kw, str(rep['阻断项']), label)

                # Entrance 2: ps-split / split_script (reuse identical job evidence as 分解图)
                ps_record = {
                    '原图': p_copy['原图'],
                    '输入锁定': p_copy['输入锁定'],
                    '生图': {'分解图': dict(p_copy['生图']['刀版图'])},
                    'PS': {'图层映射': [
                        {'清单编号': 'P01', '图层': '件A', '区域px': [0, 0, 20, 20]},
                        {'清单编号': 'P02', '图层': '件B', '区域px': [25, 0, 50, 20]},
                    ]},
                }
                ps_json = proof_dir / 'ps_rec.json'
                ps_json.write_text(json.dumps(ps_record, ensure_ascii=False), encoding='utf8')
                jsx_out = proof_dir / f'bad_{label}.jsx'
                with self.assertRaises(ValueError, msg=f'{label} should block split_script') as ctx:
                    prod.split_script(ps_json, jsx_out)
                if expected_kw:
                    self.assertIn(expected_kw, str(ctx.exception), label)
                self.assertFalse(jsx_out.exists(), label)

        # Counterexample 1: 缺记录 (missing record, raw history lacking input/output digests, failed status)
        assert_blocked(lambda p, r, w: p['生图']['刀版图'].update(运行记录=''), 'missing_record', '运行记录')
        assert_blocked(lambda p, r, w: r[pid].pop('inputs'), 'missing_input_digest', '输入摘要')
        assert_blocked(lambda p, r, w: r[pid]['outputs']['9']['images'][1].pop('sha256'), 'missing_output_digest', 'SHA-256')
        assert_blocked(lambda p, r, w: r[pid]['status'].update(completed=False), 'incomplete_status', '未完成')

        # Counterexample 2: 伪造同名图 - 输入同名但内容不同 (input/sub/ref.png had different bytes from confirmed ref.png)
        assert_blocked(
            lambda p, r, w: r[pid]['inputs']['1'].update(sha256=prod.sha(other_in)),
            'forged_same_name_input',
            '同名',
        )

        # Counterexample 3: 伪造同名图 - 输出同名替换并同步篡改核验.json 的输出SHA256
        def forge_same_name_output(p, r, w):
            Image.new('RGB', (64, 64), 'orange').save(die_img)
            h_forged = prod.sha(die_img)
            p['生图']['刀版图']['输出SHA256'] = h_forged
            p['生图']['刀版图']['一致性核验']['确认目标SHA256'] = h_forged
            p['刀版']['刀版图SHA256'] = h_forged
        assert_blocked(forge_same_name_output, 'forged_same_name_output', '同名')

        # Counterexample 4: 加载其他图 (LoadImage loaded other.png; or dual LoadImage where ref.png had zero weight)
        def load_other_image(p, r, w):
            w['1']['inputs']['image'] = 'other.png'
            r[pid]['prompt'][2]['1']['inputs']['image'] = 'other.png'
            r[pid]['inputs']['1'].update(image='other.png', subfolder='', sha256=prod.sha(other_in))
            meta2 = PngImagePlugin.PngInfo()
            meta2.add_text('prompt', json.dumps(w))
            Image.new('RGB', (64, 64), 'purple').save(die_img, pnginfo=meta2)
            h2 = prod.sha(die_img)
            r[pid]['outputs']['9']['images'][1].update(sha256=h2, bytes=die_img.stat().st_size)
            p['生图']['刀版图']['输出SHA256'] = h2
            p['生图']['刀版图']['一致性核验']['确认目标SHA256'] = h2
            p['刀版']['刀版图SHA256'] = h2
        assert_blocked(load_other_image, 'loaded_other_image', '已确认原图不符')

        def dual_load_ref_zero_weight(p, r, w):
            w['10'] = {'class_type': 'LoadImage', 'inputs': {'image': 'other.png'}}
            w['11'] = {'class_type': 'ControlNetApply', 'inputs': {'conditioning': ['3', 0], 'image': ['1', 0], 'strength': 0.0}}
            w['2']['inputs']['pixels'] = ['10', 0]
            w['3']['inputs']['positive'] = ['11', 0]
            r[pid]['prompt'][2] = json.loads(json.dumps(w))
            r[pid]['inputs']['10'] = {'image': 'other.png', 'subfolder': '', 'type': 'input', 'sha256': prod.sha(other_in), 'bytes': other_in.stat().st_size}
            meta2 = PngImagePlugin.PngInfo()
            meta2.add_text('prompt', json.dumps(w))
            Image.new('RGB', (64, 64), 'purple').save(die_img, pnginfo=meta2)
            h2 = prod.sha(die_img)
            r[pid]['outputs']['9']['images'][1].update(sha256=h2, bytes=die_img.stat().st_size)
            p['生图']['刀版图']['输出SHA256'] = h2
            p['生图']['刀版图']['一致性核验']['确认目标SHA256'] = h2
            p['刀版']['刀版图SHA256'] = h2
        assert_blocked(dual_load_ref_zero_weight, 'dual_load_ref_zero_weight', '已确认原图不符')

        # Counterexample 5: 其他任务输出 (wrong prompt_id, doctored workflow vs executed prompt, mismatched PNG prompt metadata)
        assert_blocked(lambda p, r, w: p['生图']['刀版图'].update(任务号='other-task-id'), 'wrong_task_id', '未包含任务号')
        assert_blocked(lambda p, r, w: w['3']['inputs'].update(denoise=0.55), 'workflow_mismatch_history', '不一致')

        def wrong_embedded_png_prompt(p, r, w):
            bad_meta = PngImagePlugin.PngInfo()
            other_wf = json.loads(json.dumps(wf))
            other_wf['3']['inputs']['denoise'] = 0.25
            bad_meta.add_text('prompt', json.dumps(other_wf))
            Image.new('RGB', (64, 64), 'purple').save(die_img, pnginfo=bad_meta)
            h_bad = prod.sha(die_img)
            r[pid]['outputs']['9']['images'][1].update(sha256=h_bad, bytes=die_img.stat().st_size)
            p['生图']['刀版图']['输出SHA256'] = h_bad
            p['生图']['刀版图']['一致性核验']['确认目标SHA256'] = h_bad
            p['刀版']['刀版图SHA256'] = h_bad
        assert_blocked(wrong_embedded_png_prompt, 'wrong_embedded_png_prompt', '内嵌工作流')

        # Counterexample 6: 错误分支与多输出换文件
        # 6a. Declare valid branch '9' in 核验.json, but actually submit output file from branch '6' (no ref)
        def swap_with_unreferenced_branch_file(p, r, w):
            wrong_file = proof_dir / b6.name
            wrong_file.write_bytes(b6.read_bytes())
            h6 = prod.sha(wrong_file)
            p['生图']['刀版图'].update(图片=wrong_file.name, 输出节点='9', 输出序号=0, 输出SHA256=h6)
            p['生图']['刀版图']['一致性核验']['确认目标SHA256'] = h6
            p['刀版']['刀版图SHA256'] = h6
        assert_blocked(swap_with_unreferenced_branch_file, 'branch6_file_under_node9', '输出摘要与核验图片不符')

        # 6b. Multi-output batch: omit 输出序号, out-of-range index, bool index, or swap index 0 vs 1
        assert_blocked(lambda p, r, w: p['生图']['刀版图'].update(输出序号=''), 'missing_batch_index', '输出序号')
        assert_blocked(lambda p, r, w: p['生图']['刀版图'].update(输出序号=2), 'out_of_range_index', '越界')
        assert_blocked(lambda p, r, w: p['生图']['刀版图'].update(输出序号=True), 'bool_output_index', '非负整数')
        assert_blocked(lambda p, r, w: p['生图']['刀版图'].update(输出序号=0), 'wrong_batch_index_0_for_img1', '输出摘要与核验图片不符')
        assert_blocked(lambda p, r, w: r[pid]['outputs']['9']['images'][1].update(type='temp'), 'temp_preview_output', 'output')
        assert_blocked(lambda p, r, w: r[pid]['prompt'].__setitem__(4, ['6']), 'partial_exec_excluded_node9', '执行目标')

        # Counterexample 7: 零权重或旁路工作流即使附完整真实运行记录也必须拦截
        def runtime_full_noise_bypass(p, r, w):
            w['3']['inputs']['denoise'] = 1.0
            r[pid]['prompt'][2]['3']['inputs']['denoise'] = 1.0
            meta2 = PngImagePlugin.PngInfo()
            meta2.add_text('prompt', json.dumps(w))
            Image.new('RGB', (64, 64), 'purple').save(die_img, pnginfo=meta2)
            h2 = prod.sha(die_img)
            r[pid]['outputs']['9']['images'][1].update(sha256=h2, bytes=die_img.stat().st_size)
            p['生图']['刀版图']['输出SHA256'] = h2
            p['生图']['刀版图']['一致性核验']['确认目标SHA256'] = h2
            p['刀版']['刀版图SHA256'] = h2
        assert_blocked(runtime_full_noise_bypass, 'runtime_denoise_1_bypass', '旁路或零权重')

    def _build_full_priority01_env(self):
        """Construct a complete dual-SKU, dual-task (分解图 + 刀版图 + PSD + D13) valid fixture."""
        proof_dir = self.root / 'p01_proof'
        proof_dir.mkdir(exist_ok=True)
        deliver = self.root / 'p01_deliver'
        deliver.mkdir(exist_ok=True)

        make_pdf(deliver / 'print.pdf')
        svg_path = deliver / 'cuts.svg'
        svg_path.write_text('<svg width="100mm" height="150mm" viewBox="0 0 100 150"><g id="CUT"><rect width="80" height="80"/></g></svg>', encoding='utf8')
        Image.new('RGB', (64, 64), 'crimson').save(deliver / 'product.png')
        make_pattern_png(deliver / 'd13_sku1.png')
        make_min_psd(deliver / 'master.psd', ['参考底图', 'A_主体底片', 'B_装饰滑块', 'D13_红款主纹样'])

        ref = proof_dir / 'ref.png'
        split = proof_dir / 'split.png'
        die = proof_dir / 'die.png'
        Image.new('RGB', (64, 64), 'ivory').save(ref)
        Image.new('RGB', (64, 64), 'seagreen').save(split)
        Image.new('RGB', (64, 64), 'slategray').save(die)

        d = {**self.project, '交付选择': ['分解图', '刀版图', '分层PSD']}
        profile = route.plan_route(d)['交付要求']
        proof = prod.template(profile)
        proof['原图'] = ref.name
        proof['输入锁定'] = self._make_lock(
            skus=('蓝款', '红款'),
            parts=[
                {'编号': 'P01', '款号': '蓝款', '名称': '主体底片', '数量': 1, '可见状态': '可见', '结构说明': '主结构底片', '是否背景道具': False},
                {'编号': 'P02', '款号': '红款', '名称': '装饰滑块', '数量': 1, '可见状态': '可见', '结构说明': '联动滑块', '是否背景道具': False},
            ],
            arts=[
                {'编号': 'D13-01', '款号': '蓝款', '部件': '袋身', '面别': '正面', '名称': '蓝款主纹样',
                 '可见状态': '可见', '交付形式': '独立文件', '目标文件': 'd13_sku1.png', '定位图层': '',
                 '目标尺寸mm': [100, 150], '对照记录': '已对照原图逐点核实轮廓、纹样与配色一致', '人工复核记录': None},
                {'编号': 'D13-02', '款号': '红款', '部件': '袋身', '面别': '正面', '名称': '红款主纹样',
                 '可见状态': '可见', '交付形式': '母版图层组', '目标文件': 'master.psd', '定位图层': 'D13_红款主纹样',
                 '目标尺寸mm': [100, 150], '对照记录': '已对照原图核实红款主纹样并定位至母版图层组', '人工复核记录': None},
            ],
        )
        proof['生图']['分解图'].update(
            图片=split.name, 工具='宿主带图生图', 支持参考图=True, 任务号='job-split-01',
            完成时间='2026-12-13T10:00:00+08:00',
            输入原图SHA256=prod.sha(ref), 输出SHA256=prod.sha(split),
            一致性核验=self._make_consistency(prod.sha(split), 2, 2, '2026-12-13T10:05:00+08:00'),
        )
        proof['生图']['刀版图'].update(
            图片=die.name, 工具='宿主带图生图', 支持参考图=True, 任务号='job-die-02',
            完成时间='2026-12-13T10:10:00+08:00',
            输入原图SHA256=prod.sha(ref), 输出SHA256=prod.sha(die),
            一致性核验=self._make_consistency(prod.sha(die), 2, 2, '2026-12-13T10:15:00+08:00'),
        )
        proof['PS'].update(
            用途='正式交付',
            分解图SHA256=prod.sha(split),
            PSD='master.psd',
            保存时间='2026-12-13T10:20:00+08:00',
            图层映射=[
                {'清单编号': 'P01', '图层': 'A_主体底片', '零件': '主体底片', '区域px': [0, 0, 28, 30], '数量': 1, '材质与尺寸': '金属 80x40x1.5mm', '连接与公差': '定位槽±0.1mm'},
                {'清单编号': 'P02', '图层': 'B_装饰滑块', '零件': '装饰滑块', '区域px': [32, 0, 60, 30], '数量': 1, '材质与尺寸': '金属 20x15x1.5mm', '连接与公差': '滑轨间隙0.2mm'},
            ],
            可编辑性验收=self._make_ps_editability(),
        )
        proof['刀版'].update(
            依据类型='厂模', 刀版图SHA256=prod.sha(die), 依据='厂模图纸 M-2026-01',
            矢量文件=['cuts.svg'], 预览核对=self._make_die_preview(),
        )
        proof['复核'] = {k: ('李工人工核对通过' if k != '未决项' else []) for k in proof['复核']}
        proof['文件SHA256'] = flow.scan_deliverables(deliver)['文件SHA256']
        return d, profile, proof_dir, deliver, proof, ref, split, die

    def test_priority01_end_to_end_split_die_ps_and_d13(self):
        d, _, proof_dir, deliver, proof, _, _, _ = self._build_full_priority01_env()
        p = proof_dir / '核验.json'
        p.write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')
        # Pre-PS split_script passes with full 16-1 / 16-2 / 16-3 locks
        jsx = proof_dir / 'ok.jsx'
        prod.split_script(p, jsx)
        self.assertTrue(jsx.is_file())
        # Full self_check passes with dual tasks, binary PSD layers, D13 independent + layer-group artworks, and 18-1 die preview
        rep = flow.self_check(d, deliver_dir=deliver, proof=proof_dir)
        self.assertFalse(rep['阻断项'], rep['阻断项'])
        # Web URL basis locator (non-placeholder) also passes
        proof['输入锁定']['L2依据'][0]['来源定位'] = 'https://helpx.adobe.com/photoshop/desktop/create-manage-layers/create-layer-compositions/non-destructive-editing-techniques.html（2026-12-13）'
        p.write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')
        self.assertFalse(flow.self_check(d, deliver_dir=deliver, proof=proof_dir)['阻断项'])

    def test_priority01_input_lock_l2_basis_and_d13_counterexamples(self):
        d, _, proof_dir, deliver, base_proof, ref, split, die = self._build_full_priority01_env()

        def check_bad(mutator, label, kw):
            with self.subTest(case=label):
                proof = json.loads(json.dumps(base_proof))
                mutator(proof)
                (proof_dir / '核验.json').write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')
                rep = flow.self_check(d, deliver_dir=deliver, proof=proof_dir)
                self.assertTrue(rep['阻断项'], f'{label} should be blocked')
                self.assertIn(kw, str(rep['阻断项']), label)

        check_bad(lambda p: p.pop('输入锁定'), 'missing_input_lock', '输入锁定')
        check_bad(lambda p: p['输入锁定'].update(L2依据=[]), 'missing_l2_basis', 'L2')
        check_bad(lambda p: p['输入锁定']['L2依据'][0].update(来源定位='经验判断'), 'fabricated_basis_locator', '来源定位')
        check_bad(lambda p: p['输入锁定']['L2依据'][0].update(来源定位='LIB-001'), 'bare_lib_id_no_section', '来源定位')
        check_bad(lambda p: p['输入锁定']['L2依据'][0].update(来源定位='https://example.com/fake'), 'placeholder_url_basis', '来源定位')
        check_bad(lambda p: p['输入锁定']['L2依据'][0].update(来源定位='REF-001 造型参考图'), 'ref_image_as_spec_basis', '来源定位')
        check_bad(lambda p: p['输入锁定'].update(分层等级='L3', 等级调整理由=''), 'l3_without_reason', '等级')
        check_bad(lambda p: p['输入锁定']['零件清单'][0].update(是否背景道具=True), 'background_prop_flag', '背景道具')
        check_bad(lambda p: p['输入锁定']['零件清单'][0].update(名称='木质桌面'), 'background_prop_name', '背景道具')
        check_bad(lambda p: p['输入锁定']['零件清单'][0].update(可见状态='被挡'), 'occluded_part_unconfirmed', '被挡')
        check_bad(lambda p: p['输入锁定']['画面清单'][0].update(可见状态='未知'), 'unknown_d13_unconfirmed', '未知')
        check_bad(lambda p: p['输入锁定'].update(推定区域=[{'区域': '背面纹样', '原因': '原图未展示', '用户已确认': False, '确认记录': ''}]), 'unconfirmed_provisional_area', '推定区域')
        check_bad(lambda p: p['生图']['分解图'].update(支持参考图=False), 'no_ref_capability_flag', '不支持参考图')
        check_bad(lambda p: p['生图']['分解图'].update(工具='纯文字文生图'), 'text2img_tool_rejected', '不支持参考图')
        # D13 counterexamples: skip D13, omit one SKU, substitute D13 with ref/split/die, missing PSD layer group
        check_bad(lambda p: p['输入锁定'].update(画面清单=[]), 'skip_d13_list', 'D13')
        check_bad(lambda p: p['输入锁定'].update(画面清单=[p['输入锁定']['画面清单'][0]]), 'd13_omits_second_sku', '遗漏已锁定款号')
        check_bad(lambda p: p['输入锁定']['画面清单'][0].update(目标文件='missing_d13.png'), 'd13_file_missing', '不在交付区')
        check_bad(lambda p: p['输入锁定']['画面清单'][1].update(定位图层='不存在的层'), 'd13_missing_psd_layer', '定位图层')
        check_bad(lambda p: p['输入锁定']['画面清单'][1].update(定位图层='参考底图'), 'd13_points_to_ref_layer', '定位图层')

        # D13 substituted by raw split collage bytes
        fake_d13 = deliver / 'fake_d13_is_split.png'
        fake_d13.write_bytes(split.read_bytes())
        def sub_d13_with_split(p):
            p['输入锁定']['画面清单'][0]['目标文件'] = fake_d13.name
            p['文件SHA256'] = flow.scan_deliverables(deliver)['文件SHA256']
        check_bad(sub_d13_with_split, 'd13_substituted_by_split_image', '充数')
        fake_d13.unlink()

    def test_priority01_consistency_and_ps_editability_counterexamples(self):
        d, _, proof_dir, deliver, base_proof, _, _, _ = self._build_full_priority01_env()

        def check_pre_ps_blocked(mutator, label, kw):
            with self.subTest(case=label):
                proof = json.loads(json.dumps(base_proof))
                mutator(proof)
                p = proof_dir / '核验.json'
                p.write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')
                rep = flow.self_check(d, deliver_dir=deliver, proof=proof_dir)
                self.assertTrue(rep['阻断项'], f'{label} should block self_check')
                self.assertIn(kw, str(rep['阻断项']), label)
                jsx = proof_dir / f'fail_{label}.jsx'
                with self.assertRaisesRegex(ValueError, kw):
                    prod.split_script(p, jsx)
                self.assertFalse(jsx.exists())

        # 16-3 counterexamples block BOTH ps-split AND self_check
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验']['核对维度']['文字方向'].update(结论='不通过'), 'dim_text_dir_failed', '文字方向')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(实测款数=1), 'sku_count_mismatch', '实测款数')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(实测件数=3), 'extra_part_count_mismatch', '实测件数')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(差异清单=[{'类型': '漏图案', '已解决': False, '处理说明': '待修'}]), 'unresolved_diff', '未解决差异')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(用户已确认=False), 'unconfirmed_before_ps', '未经用户确认')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(确认人='Agent'), 'agent_forged_confirmation', '不得由 Agent')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(确认时间='2026-12-13T09:59:00+08:00'), 'confirm_before_gen', '早于生图完成时间')
        check_pre_ps_blocked(lambda p: p['生图']['分解图']['一致性核验'].update(确认目标SHA256='0' * 64), 'stale_confirm_sha', '绑定摘要')
        check_pre_ps_blocked(lambda p: p['PS']['图层映射'][0].update(清单编号=''), 'missing_part_id_in_ps_map', '清单编号')

        # 03-1 PS editability & post-confirmation timing counterexamples
        def check_ps_blocked(mutator, label, kw):
            with self.subTest(case=label):
                proof = json.loads(json.dumps(base_proof))
                mutator(proof)
                (proof_dir / '核验.json').write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')
                rep = flow.self_check(d, deliver_dir=deliver, proof=proof_dir)
                self.assertTrue(rep['阻断项'], f'{label} should block self_check')
                self.assertIn(kw, str(rep['阻断项']), label)

        check_ps_blocked(lambda p: p['PS'].update(保存时间='2026-12-13T10:02:00+08:00'), 'ps_saved_before_user_confirm', '经用户确认后')
        check_ps_blocked(lambda p: p['PS']['图层映射'][0].update(图层='参考底图'), 'ref_layer_used_as_part', '参考底图')
        check_ps_blocked(lambda p: p['PS']['可编辑性验收'].update(关闭参考底图完整=False), 'hide_ref_layer_incomplete', '关闭参考底图')
        check_ps_blocked(lambda p: p['PS']['可编辑性验收'].update(产品抠图与D13分别验收=False), 'd13_not_verified_separately', '分别验收')
        check_ps_blocked(lambda p: p['PS']['可编辑性验收']['元素替换验证'].update(结论='不通过'), 'replace_test_failed', '元素替换验证')
        check_ps_blocked(lambda p: p['PS']['可编辑性验收']['单显移动验证'].update(说明='待核'), 'move_test_pending', '单显移动验证')
        check_ps_blocked(lambda p: p['PS'].update(用途='随便填'), 'invalid_ps_purpose', '正式交付')
        check_ps_blocked(lambda p: p['复核'].update(复核人='AI'), 'reviewer_is_ai', '不得填写为 Agent')

    def test_priority01_die_preview_and_layer_mode_cannot_bypass_die(self):
        d, _, proof_dir, deliver, base_proof, ref, _, die = self._build_full_priority01_env()

        def check_die_blocked(mutator, label, kw):
            with self.subTest(case=label):
                proof = json.loads(json.dumps(base_proof))
                mutator(proof)
                (proof_dir / '核验.json').write_text(json.dumps(proof, ensure_ascii=False), encoding='utf8')
                rep = flow.self_check(d, deliver_dir=deliver, proof=proof_dir)
                self.assertTrue(rep['阻断项'], f'{label} should block self_check')
                self.assertIn(kw, str(rep['阻断项']), label)

        check_die_blocked(lambda p: p['刀版'].update(依据类型='参考稿待厂核准'), 'die_ref_draft_blocks_prod', '暂停生产放行')
        check_die_blocked(lambda p: p['刀版'].update(依据='直接按刀版预览位图描边'), 'die_preview_as_size', '不得直接使用生成预览')
        check_die_blocked(lambda p: p['刀版']['预览核对'].update(无透视白底=False), 'die_preview_not_ortho_white', '无透视白底')
        check_die_blocked(lambda p: p['刀版']['预览核对'].update(仅作预览非尺寸来源=False), 'die_preview_not_marked_non_dim', '不作为尺寸来源')
        check_die_blocked(lambda p: p['刀版']['预览核对'].update(已标注要素=['外切']), 'die_preview_missing_direction', '外切')
        check_die_blocked(lambda p: p['刀版']['预览核对'].update(层序与折叠装配核对='待核'), 'die_fold_check_pending', '折叠与装配核对')

        # Crucial 03-1 / 15-3 / 18-1 rule: 工艺分层 mode MUST NOT bypass required independent 刀版图!
        layer_proof_bypass = {
            '核验模式': '工艺分层',
            '项目摘要': base_proof['项目摘要'],
            '方案': base_proof['方案'],
            '原图': ref.name,
            '工艺层': [
                {'图层': 'CUT_刀线', '作用': '模切', '规格': '0.2 mm 闭合'},
                {'图层': 'ART_主画面', '作用': '四色印刷', '规格': 'CMYK 300ppi'},
            ],
            '分层文件': {'PSD': 'layer_only.psd', '保存时间': '2026-12-13T10:20:00+08:00'},
            '复核': {'复核人': '王工', '逐层对图记录': '已核对', '印前套准记录': '已套准', '未决项': []},
            '文件SHA256': {},
        }
        make_min_psd(deliver / 'layer_only.psd', ['CUT_刀线', 'ART_主画面'])
        layer_proof_bypass['文件SHA256'] = flow.scan_deliverables(deliver)['文件SHA256']
        (proof_dir / '核验.json').write_text(json.dumps(layer_proof_bypass, ensure_ascii=False), encoding='utf8')
        rep_bypass = flow.self_check(d, deliver_dir=deliver, proof=proof_dir)
        self.assertTrue(rep_bypass['阻断项'], '工艺分层 must not bypass required 刀版图')

        # When the confirmed project does NOT require 分解图 (pure print-process product, only 刀版图),
        # 工艺分层 with locked 输入锁定 + independent 刀版图 + 刀版 + D13 passes cleanly.
        # P0-1: a project that DOES require 分解图 can never be waived by switching to 工艺分层.
        d_layer = {**d, '交付选择': ['刀版图', '分层PSD']}
        layer_profile = route.plan_route(d_layer)['交付要求']
        self.assertNotIn('分解图', layer_profile['生图任务'])
        layer_proof_ok = dict(layer_proof_bypass)
        layer_proof_ok['项目摘要'] = layer_profile['项目摘要']
        layer_proof_ok['方案'] = layer_profile['方案']
        layer_proof_ok['输入锁定'] = base_proof['输入锁定']
        layer_proof_ok['生图'] = {'刀版图': base_proof['生图']['刀版图']}
        layer_proof_ok['刀版'] = base_proof['刀版']
        (proof_dir / '核验.json').write_text(json.dumps(layer_proof_ok, ensure_ascii=False), encoding='utf8')
        rep_ok = flow.self_check(d_layer, deliver_dir=deliver, proof=proof_dir)
        self.assertFalse(rep_ok['阻断项'], rep_ok['阻断项'])



"""Priority 04 tests: Module 11 (intake & change diff), Module 14 (4 originals, trusted vault,
Excel 50-ID parsing, dynamic PPT slide count), and Module 15 (delivery-first before tool selection)."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))
import catalog
import intake
import scope

REAL_VAULT_INDEX = ROOT.parents[1] / '文创工程工具箱/资料库/文创工作室_可信资料_20261213/来源索引/资料索引.json'
REAL_LIB003 = ROOT.parents[1] / '文创工程工具箱/资料库/文创工作室_可信资料_20261213/项目原件/文创产品确认单-五感策划-工程文件要求填写版1211.xlsx'


class CatalogIntakeCases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_trusted_vault_14_1_and_14_3_role_isolation_and_sha_check(self):
        if REAL_VAULT_INDEX.is_file():
            vault = catalog.load_trusted_vault(REAL_VAULT_INDEX)
            self.assertEqual(set(vault['lib_specs']), {'LIB-001', 'LIB-002', 'LIB-003', 'LIB-004'})
            self.assertEqual(set(vault['ref_images']), {'REF-001'})
            self.assertEqual(set(vault['official_docs']), {'DOC-001'})
            self.assertEqual(len(vault['web_refs']), 17)
            for fid, entry in vault['ref_images'].items():
                self.assertFalse(entry['is_factory_spec'], fid)
            for wid, entry in vault['web_refs'].items():
                self.assertFalse(entry['is_factory_spec'], wid)

        # Role classification: nav markdown, WEB, REF, DOC must NEVER count as factory specs
        self.assertTrue(catalog.classify_catalog_source('LIB-003')['计入厂规'])
        for non_spec in ('REF-001', 'DOC-001', 'WEB-015', '资料库导航.md'):
            with self.subTest(non_spec=non_spec):
                self.assertFalse(catalog.classify_catalog_source(non_spec)['计入厂规'])

        # Tampered SHA-256 or path traversal must be blocked
        vdir = self.root / 'vault'
        (vdir / 'src').mkdir(parents=True)
        f = vdir / 'doc.txt'
        f.write_text('original', encoding='utf8')
        idx = vdir / 'src' / '资料索引.json'
        idx.write_text(json.dumps({
            'date': '2026-12-13', 'relativeTo': '..',
            'files': [{'id': 'LIB-001', 'path': 'doc.txt', 'sha256': '0' * 64, 'bytes': 8}],
            'web': [],
        }), encoding='utf8')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            catalog.load_trusted_vault(idx)

        # Path traversal blocked
        idx.write_text(json.dumps({
            'date': '2026-12-13', 'relativeTo': '..',
            'files': [{'id': 'LIB-001', 'path': '../../outside.txt', 'sha256': '0' * 64}],
            'web': [],
        }), encoding='utf8')
        with self.assertRaisesRegex(ValueError, '缺失或路径越界'):
            catalog.load_trusted_vault(idx)

    @unittest.skipUnless(REAL_LIB003.is_file(), f'缺少真实资料 LIB-003（跳过，未失败）：{REAL_LIB003}')
    def test_excel_50_ids_row30_link_empty_49_54_and_multirow_14_2(self):
        cat = catalog.parse_excel_catalog(REAL_LIB003)
        self.assertEqual(cat['产品数'], 50)
        self.assertEqual(sorted(p['编号'] for p in cat['产品列表']), list(range(1, 51)))
        self.assertEqual(set(cat['通用条款']), {'D57', 'D58', 'D59', 'D60', 'D61', 'D62', 'D63'})

        # Row 30 (ID 27) must link to Row 29 (亚克力小夜灯), never treated as no requirement
        by_row = {p['行号']: p for p in cat['产品列表']}
        r30 = by_row[30]
        self.assertEqual(r30['处理状态'], '与上行联动')
        self.assertEqual(r30['联动行号'], 29)
        self.assertIn('亚克力小夜灯', r30['品名'])

        # Rows 49-54 (IDs 45-50) have empty F column -> MUST be 待补结构与查证, NEVER 无要求
        for rnum in range(49, 55):
            with self.subTest(row=rnum):
                self.assertEqual(by_row[rnum]['处理状态'], '待补结构与查证')
                self.assertIn('不可当作无要求', by_row[rnum]['处理说明'])

        # Multi-row matching + user confirmed spec conflict preservation
        m = catalog.match_excel_rows(cat, ['均州乐集', '磁吸礼盒'], user_specs={'尺寸mm': '180×120'})
        hit_rows = {r['行号'] for r in m['命中行']}
        self.assertIn(40, hit_rows)
        self.assertIn(13, hit_rows)
        self.assertTrue(m['冲突与差异'])

        # Querying row 30 item ("木制" base) pulls row 29 automatically
        m30 = catalog.match_excel_rows(cat, ['高35mm，直径100mm'])
        self.assertIn(29, {r['行号'] for r in m30['命中行']})
        self.assertIn(30, {r['行号'] for r in m30['命中行']})

    def test_dynamic_ppt_slide_count_no_missed_pages_14_2(self):
        # Build synthetic 22-slide PPTX + valid Word docx copy to test dynamic slide discovery (>19 slides)
        lib_dir = self.root / 'dyn_lib'
        lib_dir.mkdir()
        word_name = next(iter(scope.FILES))
        orig_word = scope.LIB / word_name
        word_copy = lib_dir / word_name
        if orig_word.is_file():
            word_copy.write_bytes(orig_word.read_bytes())
        else:
            with ZipFile(word_copy, 'w') as z:
                paras = ''.join(f'<w:p><w:t>测试规范段落{i}</w:t></w:p>' for i in range(84))
                z.writestr('word/document.xml', f'<w:document xmlns:w="urn:w"><w:body>{paras}</w:body></w:document>')

        ppt_name = list(scope.FILES)[1]
        ppt_path = lib_dir / ppt_name
        with ZipFile(ppt_path, 'w') as z:
            for i in range(1, 23):
                z.writestr(f'ppt/slides/slide{i}.xml', f'<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>第{i}页测试</a:t></p:sld>')
        saved = dict(scope.FILES)
        try:
            scope.FILES[word_name] = hashlib.sha256(word_copy.read_bytes()).hexdigest()
            scope.FILES[ppt_name] = hashlib.sha256(ppt_path.read_bytes()).hexdigest()
            _, pages, _ = scope.library(lib_dir)
            self.assertEqual(len(pages), 22)
            self.assertEqual(pages[22]['标题'], '第22页测试')
        finally:
            scope.FILES.clear()
            scope.FILES.update(saved)

    def test_intake_11_units_props_conflicts_and_change_diff(self):
        # 1. 水脉通关文牒: photo prop (实物印章) flagged for confirmation, not auto-added
        d_book = intake.draft('做一套水脉通关文牒，不要CDR，只要PDF，展示图中有实物印章，尺寸130×185mm，封面改为烫金。')
        self.assertTrue(any('展示图中出现的实物道具' in q for q in d_book['问题']))
        self.assertIn('CDR', d_book['风格']['禁用'])
        self.assertTrue(any(c['字段'] == '变更指令' and '烫金' in c['值'] for c in d_book['线索']))

        # 2. 南水北调 IP 滑动标尺: outer 155x40mm vs scale span 20cm conflict detected with both units preserved
        d_ruler = intake.draft('南水北调滑动标尺外廓155×40mm，有效量程20cm。')
        self.assertTrue(any('有效量程' in q and '冲突' in q for q in d_ruler['问题']))
        span_clue = next(c for c in d_ruler['线索'] if c['字段'] == '有效量程')
        self.assertEqual(span_clue['毫米值'], 200)
        self.assertIn('20cm', span_clue['原始值'])

        # 3. 11-2 audit catches silent prop promotion & unflagged size/span conflict
        bad_doc = {
            '原文': '做一个文牒册子，封面130×185mm',
            '参数': {
                '产品': {'值': '文牒册子+实物印章', '状态': '用户明确', '依据': '图中有'},
                '尺寸': {'值': [155, 40], '状态': '用户明确', '依据': '155x40'},
                '有效量程': {'值': '20 cm', '状态': '用户明确', '依据': '20cm'},
            },
        }
        aud = intake.audit_requirement_confirmation(bad_doc, visual_props=['实物印章'])
        self.assertEqual(aud['状态'], '不通过')
        self.assertEqual(len(aud['问题']), 2)

        # 4. 11-2 diff_requirements tracks impacted downstream tasks
        old_doc = {'参数': {'工艺': {'值': '四色印刷', '状态': '用户明确'}, '尺寸': {'值': [100, 150], '状态': '用户明确'}}}
        new_doc = {'参数': {'工艺': {'值': '四色印刷+烫金', '状态': '用户明确'}, '尺寸': {'值': [120, 180], '状态': '用户明确'}}}
        diff = intake.diff_requirements(old_doc, new_doc)
        self.assertTrue(diff['有变更'])
        self.assertEqual(len(diff['变更明细']), 2)
        self.assertIn('刀版图', diff['受影响环节'])

    def test_delivery_first_before_tool_selection_15_1(self):
        # Format relation parsing: 并交 vs 任选 vs 待解释 (ambiguous slash)
        self.assertEqual(catalog.parse_format_expression('印刷交PDF和CDR')['关系'], '并交')
        self.assertEqual(catalog.parse_format_expression('印刷交CDR或PDF')['关系'], '任选')
        self.assertEqual(catalog.parse_format_expression('提交1:1 AI/PDF')['关系'], '待解释')

        items = [
            {'款号': '蓝款', '部件': '袋身', '类型': 'D13', '用途': 'D13核心纹样原稿', '状态': '必交', '格式': ['CDR'], '格式关系': '单一', '共享文件ID': 'F-BLUE', '依据': 'LIB-004 第1页'},
            {'款号': '蓝款', '部件': '袋身', '类型': 'D04', '用途': '印刷工程稿', '状态': '必交', '格式': ['CDR'], '格式关系': '单一', '共享文件ID': 'F-BLUE', '依据': 'LIB-001 文件格式'},
            {'款号': '蓝款', '部件': '外盒', '类型': 'D10', '用途': '包装印刷稿', '状态': '必交', '格式': ['CDR', 'PDF'], '格式关系': '任选', '共享文件ID': 'F-BOX', '依据': 'LIB-003 行12'},
        ]
        # 1. Unconfirmed checklist MUST block tool selection (先定格式再选工具)
        unconfirmed = catalog.build_delivery_checklist('正式生产', ['蓝款'], items, confirmed=False)
        self.assertEqual(unconfirmed['独立文件计数'], 2)  # F-BLUE shared -> counted once!
        self.assertEqual(unconfirmed['已选制作软件'], [])
        with self.assertRaisesRegex(ValueError, '先由用户确认'):
            catalog.select_tools_after_checklist(unconfirmed, ['CorelDRAW', 'Illustrator'])

        # 2. Ambiguous slash format (`待解释`) blocks tool selection
        ambig_items = list(items) + [{'款号': '蓝款', '部件': '吊牌', '类型': 'D04', '用途': '吊牌稿', '状态': '必交', '格式': ['AI', 'PDF'], '格式关系': '待解释', '依据': 'LIB-003 行43'}]
        ambig_cl = catalog.build_delivery_checklist('正式生产', ['蓝款'], ambig_items, confirmed=True)
        with self.assertRaisesRegex(ValueError, '歧义格式'):
            catalog.select_tools_after_checklist(ambig_cl, ['CorelDRAW', 'Illustrator'])

        # 3. Missing D13 SKU blocks tool selection
        missing_d13 = catalog.build_delivery_checklist('正式生产', ['蓝款', '红款'], items, confirmed=True)
        self.assertEqual(missing_d13['缺失D13款号'], ['红款'])
        with self.assertRaisesRegex(ValueError, 'D13'):
            catalog.select_tools_after_checklist(missing_d13, ['CorelDRAW', 'Illustrator'])

        # 4. Confirmed checklist when host LACKS CorelDRAW: reports gap & preserves CDR requirement (no silent downgrade!)
        confirmed = catalog.build_delivery_checklist('正式生产', ['蓝款'], items, confirmed=True)
        sel_gap = catalog.select_tools_after_checklist(confirmed, ['Illustrator', 'Photoshop'])
        self.assertEqual(sel_gap['状态'], '有能力缺口')
        self.assertTrue(sel_gap['保留原交付清单未删改'])
        self.assertTrue(any('CDR' in str(g) for g in sel_gap['能力缺口']))
        # Meanwhile optional `CDR 或 PDF` box legitimately selects PDF via Illustrator
        self.assertTrue(any(a['用途'] == '包装印刷稿' and a['格式'] == 'PDF' for a in sel_gap['工具分配']))

        # 5. Host with CorelDRAW + Illustrator -> fully ready
        sel_ok = catalog.select_tools_after_checklist(confirmed, ['CorelDRAW', 'Illustrator'])
        self.assertEqual(sel_ok['状态'], '已就绪')


if __name__ == '__main__':
    unittest.main()

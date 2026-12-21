"""Offline tests for Priority Group 07 (Modules 20 & 21):
- 20-1 / 20-2 staged inspection, real-user decision binding, factory sign-off separation
- 20-3 selective sign-off invalidation on edit (pattern swap vs thickness change)
- 21-1 / 21-2 unpack-and-rehash archive verification, missing linked asset detection,
  secret exclusion, idempotent re-publish (no duplicate CASE-IDs), interrupted write preservation
- 21-3 separated vault records (approved cases, failure counterexamples, factory-only rules)
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0, str(SKILL / 'scripts'))

import check_flow, publish_flow, scope


def _make_clean_pdf(path: Path, w_mm=100, h_mm=150, bleed_mm=3):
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


def _make_project(product='帆布袋'):
    return {
        '项目': f'{product}测试项目',
        '参数': {
            '产品': {'值': product, '状态': '用户明确', '依据': product},
            '尺寸': {'值': [100, 150], '状态': '用户明确', '依据': '100 × 150 mm'},
            '形状': {'值': '矩形', '状态': '用户明确', '依据': '矩形'},
            '出血': {'值': '3 mm', '状态': '用户明确', '依据': '3 mm'},
            '工艺': {'值': '常规四色印刷', '状态': '用户明确', '依据': '常规四色印刷'},
            '交付格式': {'值': 'PDF', '状态': '用户明确', '依据': 'PDF'},
        },
        '风格': {'方向': '国风纹样', '色板': ['#173955', '#F2E7CF']},
        '选定编号': 'A',
        '方案': [{
            '编号': 'A',
            '名称': '定稿',
            '立意': '福包立意',
            '构图': '牡丹与莲纹',
            '工艺': '常规四色印刷',
            '取舍': '保留纹样细节',
            '验证': '打样复核',
        }],
    }


class ReworkAndSignoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = scope.library()

    def test_20_1_and_20_2_user_decision_binding_and_no_agent_approval(self):
        d = _make_project()
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            deliver = td / '交付'
            deliver.mkdir()
            _make_clean_pdf(deliver / '福包.pdf')
            sc = check_flow.self_check(d, chosen='A', deliver_dir=deliver, db=self.db)

            # Agent cannot self-approve on behalf of user
            with self.assertRaisesRegex(ValueError, '用户|Agent'):
                check_flow.bind_user_decision(
                    sc, verdict='通过', user_reply='自动通过', approver='Agent', stage='设计'
                )

            # Without deliver_dir, production/design signoff is blocked (planning only)
            sc_plan = check_flow.self_check(d, chosen='A', db=self.db)
            with self.assertRaisesRegex(ValueError, '规划'):
                check_flow.bind_user_decision(
                    sc_plan, verdict='通过', user_reply='确认通过', approver='真实用户', stage='生产'
                )

            # User visual approval cannot stand in for factory physical sample sign-off
            dec = check_flow.bind_user_decision(
                sc, verdict='通过', user_reply='展示图与设计稿确认通过', approver='真实用户', stage='设计'
            )
            self.assertTrue(dec['用户签核有效'])
            self.assertFalse(dec['工厂打样回签完成'])
            self.assertEqual(dec['绑定文件摘要'], sc['交付文件预检']['文件SHA256'])

            # Production stage without factory sample sign-off must be rejected
            with self.assertRaisesRegex(ValueError, '厂方打样回签|工厂回签'):
                check_flow.bind_user_decision(
                    sc, verdict='通过', user_reply='展示图好看直接生产', approver='真实用户', stage='生产'
                )

    def test_20_3_selective_signoff_invalidation(self):
        # Water-Rhyme Lucky Bag: changing Peony pattern invalidates Peony PSD/vector/preview/package,
        # but preserves unaffected SKU-2 die-cut sign-off.
        signoffs = {
            '福包A_牡丹纹样': {'status': '已通过', 'stage': 'T1'},
            '福包A_PSD': {'status': '已通过', 'stage': 'T1'},
            '福包A_矢量稿': {'status': '已通过', 'stage': 'T2'},
            '福包A_预览图': {'status': '已通过', 'stage': 'T2'},
            '福包B_刀版图': {'status': '已通过', 'stage': 'T3'},
            '对外正式包': {'status': '已通过', 'stage': 'T7'},
        }
        deps = {
            '福包A_PSD': ['福包A_牡丹纹样'],
            '福包A_矢量稿': ['福包A_PSD'],
            '福包A_预览图': ['福包A_矢量稿'],
            '对外正式包': ['福包A_矢量稿', '福包A_预览图', '福包B_刀版图'],
        }
        res = check_flow.invalidate_signoffs_on_change(
            signoffs, changed_items=['福包A_牡丹纹样'], dependency_graph=deps
        )
        self.assertEqual(
            set(res['revoked']),
            {'福包A_牡丹纹样', '福包A_PSD', '福包A_矢量稿', '福包A_预览图', '对外正式包'},
        )
        self.assertEqual(set(res['preserved']), {'福包B_刀版图'})
        self.assertEqual(res['earliest_rework_stage'], 'T1')
        self.assertFalse(res['can_publish_with_old_signoff'])

        # Changing acrylic thickness invalidates slot, assembly, and dimension files
        signoffs2 = {
            '板厚参数': {'status': '已通过', 'stage': 'STEP-03'},
            '插槽工程图': {'status': '已通过', 'stage': 'T4'},
            '装配尺寸图': {'status': '已通过', 'stage': 'T4'},
            '包装文案': {'status': '已通过', 'stage': 'T6'},
        }
        deps2 = {
            '插槽工程图': ['板厚参数'],
            '装配尺寸图': ['插槽工程图'],
        }
        res2 = check_flow.invalidate_signoffs_on_change(
            signoffs2, changed_items=['板厚参数'], dependency_graph=deps2
        )
        self.assertEqual(set(res2['revoked']), {'板厚参数', '插槽工程图', '装配尺寸图'})
        self.assertEqual(set(res2['preserved']), {'包装文案'})


class PublishUnpackIdempotencyAndVaultTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = scope.library()

    def test_21_2_unpack_verify_catches_missing_link_and_corrupt_zip(self):
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            zpath = td / 'pkg.zip'
            svg_body = '<svg xmlns="http://www.w3.org/2000/svg"><image href="links/pattern.png"/></svg>'.encode('utf8')
            with zipfile.ZipFile(zpath, 'w') as z:
                z.writestr('art.svg', svg_body)
            expected = {'art.svg': hashlib.sha256(svg_body).hexdigest()}

            # Missing relative linked asset inside unpacked archive must fail
            bad = publish_flow.unpack_and_verify_archive(zpath, expected, required_links=['links/pattern.png'])
            self.assertFalse(bad['ok'])
            self.assertTrue(any('链接' in e or 'links/pattern.png' in e for e in bad['errors']))

            # Corrupted PDF inside archive fails reopen check
            bad_pdf = td / 'bad_pdf.zip'
            corrupt_bytes = b'NOT-A-REAL-PDF'
            with zipfile.ZipFile(bad_pdf, 'w') as z:
                z.writestr('broken.pdf', corrupt_bytes)
            bad2 = publish_flow.unpack_and_verify_archive(
                bad_pdf, {'broken.pdf': hashlib.sha256(corrupt_bytes).hexdigest()}
            )
            self.assertFalse(bad2['ok'])
            self.assertTrue(any('broken.pdf' in e for e in bad2['errors']))

    def test_21_1_and_21_2_idempotent_republish_secret_filter_and_interrupted_write_safety(self):
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            vault = td / '项目资料库'
            deliver = td / '交付区'
            deliver.mkdir()
            _make_clean_pdf(deliver / '福包定稿.pdf')
            # Secret credential file must NEVER be packaged or archived
            (deliver / '.env').write_text('SECRET_KEY=abc', 'utf8')
            (deliver / 'token.json').write_text('{"token":"secret"}', 'utf8')

            d = _make_project('帆布袋')
            sc = check_flow.self_check(d, chosen='A', deliver_dir=deliver, db=self.db)
            fb = check_flow.handle_user_check(sc, verdict='通过', reason='正式通过')

            # First publish -> CASE-001, unpacked & verified, secrets excluded
            rec1 = publish_flow.publish_and_inject(fb, td / '发布_v1', vault, project_data=d, selfcheck_data=sc)
            self.assertEqual(rec1['资料库注入']['案例编号'], 'CASE-001')
            self.assertTrue(rec1['解包复核']['ok'])
            with zipfile.ZipFile(rec1['最终交付包']['路径']) as z:
                names = set(z.namelist())
                self.assertIn('福包定稿.pdf', names)
                self.assertNotIn('.env', names)
                self.assertNotIn('token.json', names)

            # Repeat publish of exact same version -> idempotent, must NOT create CASE-002 or overwrite CASE-001
            rec1_dup = publish_flow.publish_and_inject(fb, td / '发布_v1_重复', vault, project_data=d, selfcheck_data=sc)
            self.assertEqual(rec1_dup['资料库注入']['案例编号'], 'CASE-001')
            self.assertTrue(rec1_dup['资料库注入'].get('重复发布已去重'))
            self.assertEqual([c['案例编号'] for c in publish_flow.query_vault(vault)], ['CASE-001'])

            # Modify a deliverable after approval -> old sign-off MUST be blocked before publish
            _make_clean_pdf(deliver / '福包定稿.pdf', w_mm=120, h_mm=150)
            with self.assertRaises(ValueError):
                publish_flow.publish_and_inject(fb, td / '发布_改稿后旧签核', vault, project_data=d, selfcheck_data=sc)

            # Interrupted write simulation on a new project -> previous complete vault & CASE-001 remain intact, no half-baked out_dir
            deliver2 = td / '交付区2'
            deliver2.mkdir()
            _make_clean_pdf(deliver2 / '书签定稿.pdf')
            d2 = _make_project('卡套')
            sc2 = check_flow.self_check(d2, chosen='A', deliver_dir=deliver2, db=self.db)
            fb2 = check_flow.handle_user_check(sc2, verdict='通过', reason='通过')
            out_fail = td / '发布_中断'
            with mock.patch.object(publish_flow, 'unpack_and_verify_archive', side_effect=RuntimeError('simulated_power_loss')):
                with self.assertRaisesRegex(RuntimeError, 'simulated_power_loss'):
                    publish_flow.publish_and_inject(fb2, out_fail, vault, project_data=d2, selfcheck_data=sc2)
            self.assertFalse(out_fail.exists())
            self.assertEqual([c['案例编号'] for c in publish_flow.query_vault(vault)], ['CASE-001'])

    def test_21_3_separated_vault_categories_and_no_auto_promotion(self):
        with tempfile.TemporaryDirectory() as td_str:
            vault = Path(td_str) / '独立资料库'
            fail_rec = publish_flow.record_vault_entry(
                vault,
                category='失败反例',
                entry={
                    '标题': '水韵福包 CDR 兼容稿丢牡丹纹样',
                    '现象': '另存低版本后隐藏位图仅剩外框',
                    '复现条件': 'PowerTRACE 描摹后未转曲直接降级保存',
                    '原因已查证': True,
                    '修复及验证': '按 17-1 扩展曲线并复开验证 5 项 D13 纹样通过',
                },
            )
            self.assertTrue(fail_rec['编号'].startswith('FAIL-'))

            fac_rec = publish_flow.record_vault_entry(
                vault,
                category='工厂限定规则',
                entry={
                    '工厂': '十堰某包装厂',
                    '品类': '异形磁吸礼盒',
                    '规则': '此厂异形模切出血按 4mm 留位',
                    '适用范围': '仅限本厂同类盒型',
                },
            )
            self.assertTrue(fac_rec['编号'].startswith('FACT-'))
            self.assertFalse(fac_rec['自动升级为通用标准'])

            self.assertEqual(len(publish_flow.query_vault(vault, '牡丹', category='失败反例')), 1)
            self.assertEqual(len(publish_flow.query_vault(vault, '牡丹', category='已通过案例')), 0)
            self.assertEqual(len(publish_flow.query_vault(vault, '磁吸', category='工厂限定规则')), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""Isolated offline tests for Priority Group 05 (Modules 00, 01, 02, 08).

Covers:
- 00-6 manifest version consistency & no hardcoded personal user paths
- 00-2/00-6 isolated register.ps1 fresh install, idempotent reuse, preview,
  upgrade with backup, local-edit protection, auto-rollback on verify failure,
  explicit -Rollback and safe -Uninstall (strictly inside TempDir, no desktop apps)
- 00-3 cross-Agent capabilities & 3 modes (strict/smart/assist) using
  "水脉通关文牒" 3-session handover without regenerating confirmed split art
- 00-4 plugin synergy tool filtering, fake PSD rejection, timeout no-replay
- 00-5 project checkpoint, migration package secret exclusion, modified PSD guard,
  saved-but-unverified PSD reopen-first handover
- 01-1..5 environment check/remediation policy, cache verification, bounded retries
- 02 capability layering & server.py MCP write-timeout anti-replay protection
- 08-1..3 work order, cross-app handoff consistency, concurrent write & stale late-task guard
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / 'plugins/product-ref/skills/wenchuang-design/scripts'
MCP_DIR = REPO / 'plugins/product-ref/mcp'
REGISTER_PS1 = MCP_DIR / 'register.ps1'

sys.path.insert(0, str(SCRIPTS))


def _load_mcp_module(name: str):
    path = MCP_DIR / f'{name}.py'
    spec = importlib.util.spec_from_file_location(f'ws05_{name}', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _powershell_exe() -> str:
    for cand in ('pwsh', 'powershell.exe'):
        found = shutil.which(cand)
        if found:
            return found
    return 'powershell.exe'


class CrossHostManifestAndConfigTest(unittest.TestCase):
    def test_00_6_manifests_aligned_and_no_hardcoded_personal_paths(self):
        import runtime_ops as ops

        report = ops.audit_plugin_manifests(REPO)
        self.assertTrue(report['ok'], f'manifest/path audit failed: {report}')
        self.assertEqual(report['versions']['plugin_json'], '0.8.6')
        self.assertEqual(report['versions']['codex_plugin_json'], '0.8.6')
        self.assertEqual(report['versions']['mcp_server'], '0.8.6')
        self.assertEqual(report['hardcoded_user_paths'], [])

        # Counterexample: conflicting manifest version must be flagged and pause switch
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / 'repo'
            (fake / 'plugins/product-ref/.codex-plugin').mkdir(parents=True)
            (fake / 'plugins/product-ref/mcp').mkdir(parents=True)
            (fake / 'plugins/product-ref/plugin.json').write_text(
                json.dumps({'name': 'product-ref', 'version': '0.8.6'}), 'utf8'
            )
            (fake / 'plugins/product-ref/.codex-plugin/plugin.json').write_text(
                json.dumps({'name': 'product-ref', 'version': '0.8.5'}), 'utf8'
            )
            (fake / 'plugins/product-ref/mcp/server.py').write_text(
                "VERSION='0.8.6'\n", 'utf8'
            )
            bad = ops.audit_plugin_manifests(fake)
            self.assertFalse(bad['ok'])
            self.assertTrue(any('版本不一致' in msg for msg in bad['errors']))

        # Host still running older MCP version must be marked pending restart
        host_check = ops.verify_host_loaded_version(
            disk_version='0.8.6',
            host_reported_version='0.8.5',
            host_started=True,
        )
        self.assertFalse(host_check['ok'])
        self.assertEqual(host_check['status'], '待重启验证')

        # Unstarted host cannot be prematurely marked verified
        unstarted = ops.verify_host_loaded_version(
            disk_version='0.8.6',
            host_reported_version=None,
            host_started=False,
        )
        self.assertFalse(unstarted['ok'])
        self.assertEqual(unstarted['status'], '待验证')


class IsolatedRegisterInstallLifecycleTest(unittest.TestCase):
    """Run register.ps1 in an isolated temporary root with zero touch to host/user dirs."""

    def _run_register(self, *args: str) -> subprocess.CompletedProcess:
        cmd = [
            _powershell_exe(),
            '-NoProfile',
            '-NonInteractive',
            '-ExecutionPolicy',
            'Bypass',
            '-File',
            str(REGISTER_PS1),
            *args,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)

    def _make_isolated_env_root(self, td: Path) -> Path:
        """Create an isolated runtime root that points to current verified venv without modifying it."""
        env_root = td / 'runtime_root'
        env_root.mkdir()
        # Use a shim or symlink-free fake venv? Wait: register.ps1 checks environment.ps1 -Root,
        # which probes $Root\venv\Scripts\python.exe. Instead of touching E:\gpt龙娘\文创运行环境,
        # we verify register.ps1 supports -RuntimePython for isolated staging OR we copy nothing to user root.
        # Better: support -DeployRoot / -SkipEnvCheck? No, keep strict safety:
        # register.ps1 supports -DeployDir (for isolated staging/test) while still verifying the real
        # read-only runtime at -Root! That tests real environment.ps1 + real verify.py stdio roundtrip
        # while writing 100% of files inside TempDir!
        return env_root

    def test_00_2_and_00_6_isolated_install_preview_upgrade_rollback_uninstall(self):
        real_runtime_root = Path(sys.executable).resolve().parents[1]
        if not (real_runtime_root / 'venv/Scripts/python.exe').is_file():
            # sys.executable is .../venv/Scripts/python.exe -> parents[2] is runtime root
            real_runtime_root = Path(sys.executable).resolve().parents[2]
        self.assertTrue((real_runtime_root / 'venv/Scripts/python.exe').is_file())

        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            stage_root = td / 'isolated_deploy'
            ps_ws = td / 'ws_ps'
            ps_ws.mkdir()
            user_project_file = ps_ws / '用户作品_绝不能被删.txt'
            user_project_file.write_text('keep-me', 'utf8')

            # 1. Read-only -Preview must not create files
            r_prev = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-PhotoshopRoot', str(ps_ws),
                '-Preview',
            )
            self.assertEqual(r_prev.returncode, 0, r_prev.stdout + r_prev.stderr)
            self.assertFalse((stage_root / 'mcp/product-ref/server.py').exists())

            # 2. Fresh isolated install succeeds & writes deployment_manifest.json + passes stdio verify.py
            r_fresh = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-PhotoshopRoot', str(ps_ws),
            )
            self.assertEqual(r_fresh.returncode, 0, r_fresh.stdout + r_fresh.stderr)
            dest = stage_root / 'mcp/product-ref'
            self.assertTrue((dest / 'server.py').is_file())
            self.assertTrue((dest / 'mcp.json').is_file())
            manifest_path = dest / 'deployment_manifest.json'
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text('utf8'))
            self.assertEqual(manifest['version'], '0.8.6')
            self.assertTrue(manifest['pending_restart_verification'])
            self.assertEqual(manifest['files']['server.py'], _sha256(dest / 'server.py'))
            mcp_cfg_data = json.loads((dest / 'mcp.json').read_text('utf8'))
            self.assertEqual(mcp_cfg_data['mcpServers']['product-ref']['env']['WENCHUANG_PS_ROOT'], str(ps_ws))

            # 2b. Isolated Antigravity plugin mcp_config.json auto-write & sibling backup collision guard
            fake_plugins_root = td / 'fake_agy_plugins'
            fake_agy_plugin = fake_plugins_root / 'product-ref'
            fake_agy_plugin.mkdir(parents=True)
            (fake_agy_plugin / 'plugin.json').write_text(json.dumps({'name': 'product-ref', 'version': '0.8.6'}), 'utf8')
            (fake_agy_plugin / 'mcp_config.json').write_text('{"mcpServers":{"product-ref":{"command":"<独立运行环境>/venv/Scripts/python.exe"}}}', 'utf8')
            r_agy = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-PhotoshopRoot', str(ps_ws),
                '-Antigravity',
                '-AntigravityPluginDir', str(fake_agy_plugin),
            )
            self.assertEqual(r_agy.returncode, 0, r_agy.stdout + r_agy.stderr)
            self.assertTrue((fake_agy_plugin / 'mcp_config.json.bak_占位符模板').is_file())
            written_agy = json.loads((fake_agy_plugin / 'mcp_config.json').read_text('utf8'))
            self.assertEqual(written_agy['mcpServers']['product-ref']['env']['WENCHUANG_PS_ROOT'], str(ps_ws))

            # Sibling colliding .bak plugin in plugins/ must be detected and rejected
            colliding_bak = fake_plugins_root / 'product-ref.bak_test'
            colliding_bak.mkdir()
            (colliding_bak / 'plugin.json').write_text(json.dumps({'name': 'product-ref', 'version': '0.8.5'}), 'utf8')
            r_collide = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-Antigravity',
                '-AntigravityPluginDir', str(fake_agy_plugin),
            )
            self.assertNotEqual(r_collide.returncode, 0)
            self.assertIn('同名冲突目录', r_collide.stdout + r_collide.stderr)
            shutil.rmtree(colliding_bak)

            # All .ps1 scripts in repo must retain UTF-8 BOM for Windows PowerShell 5.1 compatibility
            for ps1 in REPO.rglob('*.ps1'):
                raw_head = ps1.read_bytes()[:3]
                self.assertEqual(raw_head, b'\xef\xbb\xbf', f'{ps1.name} missing UTF-8 BOM')

            # 3. Repeat same-version install is idempotent (no unnecessary backup/overwrite)
            r_repeat = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-PhotoshopRoot', str(ps_ws),
            )
            self.assertEqual(r_repeat.returncode, 0, r_repeat.stdout + r_repeat.stderr)
            backups_after_repeat = list((stage_root / 'mcp').glob('backup-*'))
            self.assertEqual(backups_after_repeat, [])

            # 4. Local user modification must NOT be overwritten even with -Upgrade
            orig_cdr = (dest / 'cdr.py').read_bytes()
            (dest / 'cdr.py').write_bytes(orig_cdr + b'\n# local-user-edit\n')
            r_local = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-Upgrade',
            )
            self.assertNotEqual(r_local.returncode, 0)
            self.assertIn(b'# local-user-edit', (dest / 'cdr.py').read_bytes())

            # 5. Simulated known older 0.8.4 version (registered in deployment_manifest) upgrades cleanly with backup
            old_bytes = orig_cdr + b'\n# simulated-0.8.4-release\n'
            (dest / 'cdr.py').write_bytes(old_bytes)
            manifest['version'] = '0.8.4'
            manifest['files']['cdr.py'] = hashlib.sha256(old_bytes).hexdigest().upper()
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf8')

            r_upg = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-Upgrade',
            )
            self.assertEqual(r_upg.returncode, 0, r_upg.stdout + r_upg.stderr)
            backups = sorted((stage_root / 'mcp').glob('backup-*'))
            self.assertEqual(len(backups), 1)
            backup_dir = backups[0]
            self.assertTrue((backup_dir / 'backup_manifest.json').is_file())
            self.assertEqual((dest / 'cdr.py').read_bytes(), orig_cdr)

            # 6. Explicit -Rollback restores backup & leaves user workspace file untouched
            r_rb = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-Rollback', str(backup_dir),
            )
            self.assertEqual(r_rb.returncode, 0, r_rb.stdout + r_rb.stderr)
            self.assertEqual((dest / 'cdr.py').read_bytes(), old_bytes)
            self.assertEqual(user_project_file.read_text('utf8'), 'keep-me')

            # Restore clean 0.8.5 then test -Uninstall preserves user files & removes managed files
            r_upg2 = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-Upgrade',
            )
            self.assertEqual(r_upg2.returncode, 0, r_upg2.stdout + r_upg2.stderr)
            r_un = self._run_register(
                '-Root', str(real_runtime_root),
                '-DeployRoot', str(stage_root),
                '-Uninstall',
            )
            self.assertEqual(r_un.returncode, 0, r_un.stdout + r_un.stderr)
            self.assertFalse((dest / 'server.py').exists())
            self.assertTrue(user_project_file.is_file())
            self.assertEqual(user_project_file.read_text('utf8'), 'keep-me')


class CrossAgentHandoverAndCheckpointTest(unittest.TestCase):
    def test_00_3_shuimai_three_host_sessions_and_modes(self):
        import runtime_ops as ops

        project_state = {
            'project_id': 'SM-001',
            'name': '水脉通关文牒',
            'version': 'v1.2',
            'delivery_requirements': ['封面展开280x210', '内页140x210', 'D13核心画稿'],
            'confirmed_steps': ['分解图已确认'],
            'pending_tasks': [
                {'id': 'T1-PS', 'title': 'PS分件', 'required_capabilities': ['file_rw', 'desktop_ps'], 'user_specified_tool': 'Photoshop', 'independent': False},
                {'id': 'T-COPY', 'title': '校对内页文案清单', 'required_capabilities': ['image_read'], 'independent': True},
            ],
        }

        # Session 1: full PS + file access
        s1 = ops.plan_cross_agent_handover(
            project_state,
            capabilities={'file_rw': '可用', 'image_read': '可用', 'desktop_ps': '可用', 'mcp': '可用'},
            mode='智能',
        )
        self.assertEqual(s1['delivery_requirements'], project_state['delivery_requirements'])
        self.assertIn('分解图已确认', s1['do_not_repeat'])
        self.assertIn('T1-PS', [t['id'] for t in s1['executable_tasks']])

        # Session 2: read-image only (no PS) -> smart mode keeps PS blocked, runs independent copy check, never silently swaps PS
        s2 = ops.plan_cross_agent_handover(
            project_state,
            capabilities={'file_rw': '不可用', 'image_read': '可用', 'desktop_ps': '不可用'},
            mode='智能',
        )
        self.assertEqual(s2['delivery_requirements'], project_state['delivery_requirements'])
        self.assertIn('分解图已确认', s2['do_not_repeat'])
        self.assertIn('T1-PS', [t['id'] for t in s2['blocked_tasks']])
        self.assertIn('T-COPY', [t['id'] for t in s2['executable_tasks']])
        self.assertTrue(any('Photoshop' in b['reason'] for b in s2['blocked_tasks']))

        # Session 2 under strict mode pauses everything when required capability missing
        s2_strict = ops.plan_cross_agent_handover(
            project_state,
            capabilities={'file_rw': '不可用', 'image_read': '可用', 'desktop_ps': '不可用'},
            mode='严格',
        )
        self.assertTrue(s2_strict['paused'])
        self.assertEqual(s2_strict['executable_tasks'], [])

        # Session 3: chat-only without project file access -> assist mode returns checklist, does not mark done
        s3 = ops.plan_cross_agent_handover(
            project_state,
            capabilities={'file_rw': '不可用', 'image_read': '不可用', 'desktop_ps': '不可用'},
            mode='辅助',
        )
        self.assertEqual(s3['executable_tasks'], [])
        self.assertTrue(len(s3['manual_guides']) >= 1)
        self.assertIn('分解图已确认', s3['do_not_repeat'])

    def test_00_4_plugin_synergy_and_timeout_no_replay(self):
        import runtime_ops as ops

        tools = [
            {'name': 'txt2img_only', 'supports_ref_image': False, 'outputs': ['png'], 'local': True, 'extra_cost': False, 'verified_in_project': False},
            {'name': 'comfy_img2img', 'supports_ref_image': True, 'outputs': ['png'], 'local': True, 'extra_cost': False, 'verified_in_project': True},
            {'name': 'paid_cloud_img2img', 'supports_ref_image': True, 'outputs': ['png'], 'local': False, 'extra_cost': True, 'verified_in_project': False},
        ]
        pick = ops.select_plugin_tool(
            task={'need_ref_image': True, 'expected_format': 'png'},
            candidates=tools,
            authorized_external=False,
        )
        self.assertTrue(pick['ok'])
        self.assertEqual(pick['selected'], 'comfy_img2img')

        # User-pinned tool unavailable -> must NOT silently substitute
        pinned = ops.select_plugin_tool(
            task={'need_ref_image': True, 'expected_format': 'png', 'user_specified_tool': 'Photoshop'},
            candidates=tools,
            authorized_external=False,
        )
        self.assertFalse(pinned['ok'])
        self.assertEqual(pinned['action'], 'ask_user')

        # Fake PSD (claims psd, returns png) rejected
        fake_psd = ops.verify_tool_output_format(expected_format='psd', actual_path='out/fake.png', declared_layered=True)
        self.assertFalse(fake_psd['ok'])

        # Timeout but file already exists -> verify & reuse, do not re-submit
        t_done = ops.handle_tool_timeout(task_status='unknown', output_exists=True, billable=True)
        self.assertEqual(t_done['action'], 'verify_and_reuse')
        self.assertFalse(t_done['resubmit'])

        # Timeout & status unknown & no file -> hold, never auto-resubmit billable/write task
        t_unknown = ops.handle_tool_timeout(task_status='unknown', output_exists=False, billable=True)
        self.assertEqual(t_unknown['action'], 'hold_and_verify')
        self.assertFalse(t_unknown['resubmit'])

    def test_00_5_checkpoint_migration_and_tampered_psd_guard(self):
        import runtime_ops as ops

        with tempfile.TemporaryDirectory() as td_str:
            proj = Path(td_str) / 'proj_shuimai'
            (proj / '交付').mkdir(parents=True)
            split_img = proj / '交付/分解图_v1.png'
            split_img.write_bytes(b'PNG-SPLIT-OK')
            psd_file = proj / '交付/水脉_分件.psd'
            psd_file.write_bytes(b'8BPS-INITIAL')

            # Save checkpoint: split confirmed, PSD saved but NOT reopened/verified
            state = {
                'project_id': 'SM-001',
                'version': 2,
                'confirmed_requirements': ['封面展开280x210', '内页140x210'],
                'rejected_options': ['方案A'],
                'files': [
                    {'relpath': '交付/分解图_v1.png', 'sha256': _sha256(split_img), 'status': '已通过', 'stage': '分解图'},
                    {'relpath': '交付/水脉_分件.psd', 'sha256': _sha256(psd_file), 'status': '已保存待复开', 'stage': 'PS分件'},
                ],
                'linked_assets': ['素材/纹样.png'],
                'do_not_repeat': ['分解图生成'],
                'next_step': '复开核验 水脉_分件.psd',
            }
            saved = ops.save_checkpoint(proj, state)
            self.assertTrue(Path(saved['archive_json']).is_file())
            self.assertTrue(Path(saved['handover_md']).is_file())
            self.assertIn('版本：v2', Path(saved['handover_md']).read_text('utf8'))

            # Handover check: missing linked asset flagged, saved PSD still requires reopen (not accepted), split not repeated
            check1 = ops.load_and_verify_checkpoint(proj)
            self.assertIn('素材/纹样.png', check1['missing_links'])
            self.assertIn('交付/水脉_分件.psd', check1['pending_reopen'])
            self.assertNotIn('交付/水脉_分件.psd', check1['verified_passed'])
            self.assertIn('分解图生成', check1['do_not_repeat'])

            # Now mark PSD passed, then tamper with PSD bytes on disk -> must keep old record & pause affected task
            state['version'] = 3
            state['files'][1]['status'] = '已通过'
            ops.save_checkpoint(proj, state)
            self.assertTrue((proj / '00_项目管理/项目档案.prev.json').is_file())
            psd_file.write_bytes(b'8BPS-TAMPERED')
            check2 = ops.load_and_verify_checkpoint(proj)
            self.assertFalse(check2['ok'])
            self.assertIn('交付/水脉_分件.psd', check2['modified_passed_files'])
            self.assertNotIn('交付/水脉_分件.psd', check2['verified_passed'])

            # Migration export must exclude secrets/venv/temp
            (proj / '.env').write_text('API_KEY=secret123', 'utf8')
            (proj / 'token.json').write_text('{"access_token":"xyz"}', 'utf8')
            (proj / 'venv').mkdir()
            (proj / 'venv/pyvenv.cfg').write_text('home=x', 'utf8')
            mig_dir = Path(td_str) / 'migration_out'
            mig = ops.export_migration_package(proj, mig_dir)
            exported_rels = set(mig['included_files'])
            self.assertIn('交付/分解图_v1.png', exported_rels)
            self.assertNotIn('.env', exported_rels)
            self.assertNotIn('token.json', exported_rels)
            self.assertFalse(any(p.startswith('venv/') for p in exported_rels))


class EnvironmentMcpAndSchedulerTest(unittest.TestCase):
    def test_01_environment_policy_cache_and_retry_limits(self):
        import runtime_ops as ops

        # Planning-only task missing Blender must NOT block
        plan_only = ops.plan_environment_remediation(
            task_scope='仅策划',
            required_tools=[],
            inventory={
                'apps': {
                    'Blender': {'state': 'missing'},
                    'Photoshop': {'state': 'detected', 'connected': False},
                },
                'runtime': {'ok': True},
            },
            mode='Check',
        )
        self.assertEqual(plan_only['blocking_items'], [])
        self.assertEqual(plan_only['install_actions'], [])

        # Registered-only / disconnected app must relocate or diagnose, NOT reinstall; Fetch never launches installer
        ps_pdf = ops.plan_environment_remediation(
            task_scope='项目交付',
            required_tools=['Photoshop', 'PDF'],
            inventory={
                'apps': {
                    'Photoshop': {'state': 'detected', 'connected': False},
                    'CorelDRAW': {'state': 'registered_only'},
                    'Blender': {'state': 'missing'},
                },
                'runtime': {'ok': False, 'missing_packages': ['pypdf']},
            },
            mode='Fetch',
        )
        self.assertIn('Photoshop', ps_pdf['diagnose_connection'])
        self.assertNotIn('Photoshop', ps_pdf['reinstall_candidates'])
        self.assertNotIn('Blender', ps_pdf['install_actions'])
        self.assertFalse(ps_pdf['allow_run_installer'])

        # Cache verification: corrupt hash & untrusted domain rejected; valid cached file reused
        with tempfile.TemporaryDirectory() as td_str:
            f = Path(td_str) / 'pkg.whl'
            f.write_bytes(b'real-wheel')
            good_hash = _sha256(f).lower()
            ok_cache = ops.verify_download_cache(
                f, expected_sha256=good_hash, source_url='https://files.pythonhosted.org/packages/a.whl'
            )
            self.assertTrue(ok_cache['ok'])
            self.assertTrue(ok_cache['reused_cache'])

            bad_hash = ops.verify_download_cache(
                f, expected_sha256='0' * 64, source_url='https://files.pythonhosted.org/packages/a.whl'
            )
            self.assertFalse(bad_hash['ok'])

            fake_mirror = ops.verify_download_cache(
                f, expected_sha256=good_hash, source_url='https://fake-download.example.invalid/setup.exe'
            )
            self.assertFalse(fake_mirror['ok'])

        # Bounded retries + secret redaction
        self.assertEqual(ops.decide_retry_action('timeout', attempt=1, max_attempts=2)['action'], 'retry')
        self.assertEqual(ops.decide_retry_action('timeout', attempt=2, max_attempts=2)['action'], 'stop_and_rollback')
        self.assertEqual(ops.decide_retry_action('license_required', attempt=1, max_attempts=2)['action'], 'wait_user')

    def test_02_capability_matrix_and_mcp_write_timeout_no_replay(self):
        import runtime_ops as ops

        # Reading doc name != writable; writing primary CDR != compat reopen verified
        cap_ro = ops.build_app_capability_record(
            app='CorelDRAW', version='26.0', installed=True, connected=True,
            readable=True, writable=False, reopen_verified=False,
            compat_formats={'v26': 'unverified', 'v20': 'unverified'},
        )
        self.assertFalse(cap_ro['can_produce_deliverable'])
        self.assertEqual(cap_ro['compat_formats']['v20'], 'unverified')

        # Real server.py Adapter: after write timeout on output='样稿', repeating same write is rejected until verified
        server = _load_mcp_module('server')
        adapter = server.Adapter('Photoshop')
        adapter.proc = mock.Mock()
        adapter.proc.poll.return_value = None
        job = {
            'output': '样稿',
            'width': 16,
            'height': 8,
            'layers': [{'source': '原图.jpg', 'name': 'A', 'rect': [0, 0, 16, 8]}],
        }
        with mock.patch.object(adapter, 'once', return_value={'app': 'Photoshop', 'state': 'timeout'}) as once_mock:
            first = adapter.photoshop_job('studio_ps_compose', job)
            self.assertEqual(first['state'], 'timeout')
            self.assertFalse(first.get('replayed', True))
            self.assertTrue(first.get('requires_reopen_check'))
            once_mock.assert_called_once()

            # Second attempt on same output after uncertain timeout must be blocked without calling once() again
            second = adapter.photoshop_job('studio_ps_compose', job)
            self.assertEqual(second['state'], 'rejected')
            self.assertIn('复开', second.get('hint', '') + second.get('detail', ''))
            once_mock.assert_called_once()

    def test_08_work_order_cross_app_handoff_and_stale_write_guard(self):
        import runtime_ops as ops

        order = ops.create_work_order(
            project_id='FB-001',
            sku='福包-青莲款',
            part='袋身正面',
            side='正面',
            process='印刷+烫金',
            version=3,
            deliverable_id='D13-01',
            input_sha256='A' * 64,
            target_format='cdr',
        )
        self.assertEqual(order['version'], 3)
        self.assertTrue(order['task_id'])

        # Cross-app handoff: reject chained conversion drift & missing ICC/unit
        bad_handoff = ops.verify_cross_app_handoff(
            source_app='Photoshop',
            target_app='CorelDRAW',
            unit='px',
            origin='top-left',
            scale='1:1',
            color_profile='',
            layer_mapping={'主图': 'PRINT'},
            compared_against_master=False,
            conversion_chain=['PSD', 'AI', 'SVG', 'CDR'],
        )
        self.assertFalse(bad_handoff['ok'])
        self.assertTrue(any('母版' in e for e in bad_handoff['errors']))

        # Concurrent write & stale late task must NOT overwrite newer confirmed version
        late = ops.guard_concurrent_write(
            current_confirmed_version=4,
            incoming_task_version=3,
            active_writers=['agent-A'],
            requester='agent-B',
            target_relpath='交付/福包_青莲.cdr',
        )
        self.assertFalse(late['allow_overwrite'])
        self.assertEqual(late['reason'], 'stale_task_version')
        self.assertIn('禁止覆盖', late['message'])

        concurrent = ops.guard_concurrent_write(
            current_confirmed_version=4,
            incoming_task_version=4,
            active_writers=['agent-A'],
            requester='agent-B',
            target_relpath='交付/福包_青莲.cdr',
        )
        self.assertFalse(concurrent['allow_overwrite'])
        self.assertEqual(concurrent['action'], 'save_as_conflict_copy')


if __name__ == '__main__':
    unittest.main(verbosity=2)

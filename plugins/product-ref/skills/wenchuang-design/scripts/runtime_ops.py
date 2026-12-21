"""Cross-host compatibility, install/upgrade audit, checkpoint handover,
environment remediation policy, MCP capability layering, and multi-app
task scheduling guards (Modules 00, 01, 02, 08 — stdlib only).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlparse

PERSONAL_PATH_RE = re.compile(
    r'(?i)(?:[A-Z]:[\\/]+Users[\\/]+(?!<)[^\\/\s"\'<>]+)'
)
ALLOWED_OFFICIAL_HOSTS = (
    'files.pythonhosted.org',
    'pypi.org',
    'www.python.org',
    'download.blender.org',
    'www.corel.com',
    'helpx.adobe.com',
    'download.microsoft.com',
)
SECRET_NAME_PATTERNS = (
    '.env',
    'token.json',
    'credentials.json',
    'secret',
    'apikey',
    'api_key',
    '.pem',
    '.key',
)
SKIP_MIGRATION_DIRS = {'venv', '.venv', '__pycache__', '.git', 'downloads', 'cache', 'tmp'}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest().upper()


def _read_server_version(server_py: Path) -> str:
    if not server_py.is_file():
        return ''
    text = server_py.read_text('utf-8', errors='ignore')
    m = re.search(r"(?m)^VERSION\s*=\s*['\"]([^'\"]+)['\"]", text)
    return m.group(1) if m else ''


def audit_plugin_manifests(repo_root: Path | str) -> dict:
    """00-6: Verify manifest versions match across hosts and scan for leaked personal paths."""
    root = Path(repo_root).resolve()
    plugin_root = root / 'plugins/product-ref'
    p_main = plugin_root / 'plugin.json'
    p_codex = plugin_root / '.codex-plugin/plugin.json'
    p_server = plugin_root / 'mcp/server.py'

    errors: list[str] = []
    versions = {'plugin_json': None, 'codex_plugin_json': None, 'mcp_server': None}

    if p_main.is_file():
        versions['plugin_json'] = json.loads(p_main.read_text('utf-8-sig')).get('version')
    else:
        errors.append(f'缺少清单文件：{p_main}')

    if p_codex.is_file():
        versions['codex_plugin_json'] = json.loads(p_codex.read_text('utf-8-sig')).get('version')
    else:
        errors.append(f'缺少 Codex 清单文件：{p_codex}')

    versions['mcp_server'] = _read_server_version(p_server) or None
    if not versions['mcp_server']:
        errors.append(f'无法读取 MCP 服务端版本：{p_server}')

    distinct = {v for v in versions.values() if v}
    if len(distinct) > 1 or any(v is None for v in versions.values()):
        errors.append(
            f"多份插件清单版本不一致，暂停切换：{versions}"
        )

    hardcoded: list[dict] = []
    scan_targets = [
        root / 'AGENTS.md',
        plugin_root / 'mcp_config.json',
        plugin_root / 'rules/AGENTS.md',
        plugin_root / 'skills/wenchuang-environment/SKILL.md',
        plugin_root / 'skills/wenchuang-market/SKILL.md',
        plugin_root / 'skills/wenchuang-design/SKILL.md',
    ]
    for fp in scan_targets:
        if not fp.is_file():
            continue
        text = fp.read_text('utf-8', errors='ignore')
        for lineno, line in enumerate(text.splitlines(), 1):
            m = PERSONAL_PATH_RE.search(line)
            if m:
                hardcoded.append({
                    'file': fp.relative_to(root).as_posix(),
                    'line': lineno,
                    'match': m.group(0),
                })

    if hardcoded:
        errors.append(f'发现 {len(hardcoded)} 处硬编码个人用户目录，跨机迁移将失效')

    return {
        'ok': not errors,
        'versions': versions,
        'hardcoded_user_paths': hardcoded,
        'errors': errors,
    }


def verify_host_loaded_version(
    disk_version: str,
    host_reported_version: str | None,
    host_started: bool,
) -> dict:
    """00-6: Never mark unstarted or stale-loaded host as verified."""
    if not host_started:
        return {
            'ok': False,
            'status': '待验证',
            'disk_version': disk_version,
            'host_reported_version': host_reported_version,
            'reason': '宿主未启动，无法验证实际加载版本，不得提前标为成功。',
        }
    if host_reported_version != disk_version:
        return {
            'ok': False,
            'status': '待重启验证',
            'disk_version': disk_version,
            'host_reported_version': host_reported_version,
            'reason': f'宿主仍加载旧版本（{host_reported_version} != 磁盘 {disk_version}），需重启宿主或新会话后复验。',
        }
    return {
        'ok': True,
        'status': '已验证',
        'disk_version': disk_version,
        'host_reported_version': host_reported_version,
        'reason': '磁盘版本与宿主实际加载版本一致。',
    }


def plan_cross_agent_handover(
    project_state: dict,
    capabilities: dict[str, str],
    mode: str = '智能',
) -> dict:
    """00-3: Cross-Agent capability check & 3 modes (严格 / 智能 / 辅助)."""
    if mode not in ('严格', '智能', '辅助'):
        raise ValueError(f'不支持的处理模式：{mode}')

    do_not_repeat = list(project_state.get('confirmed_steps', []))
    delivery_reqs = list(project_state.get('delivery_requirements', []))
    pending = list(project_state.get('pending_tasks', []))

    executable: list[dict] = []
    blocked: list[dict] = []
    manual_guides: list[dict] = []

    for task in pending:
        req_caps = list(task.get('required_capabilities', []))
        missing = [c for c in req_caps if capabilities.get(c, '不可用') != '可用']
        pinned = task.get('user_specified_tool')

        if not missing:
            executable.append(task)
            continue

        reason_parts = [f'缺少必需能力：{", ".join(missing)}']
        if pinned:
            reason_parts.append(f'用户明确指定工具 {pinned}，更换前须先征得用户同意')
        reason = '；'.join(reason_parts)

        blocked.append({
            'id': task.get('id'),
            'title': task.get('title'),
            'missing_capabilities': missing,
            'user_specified_tool': pinned,
            'reason': reason,
            'status': '待办（受阻）',
        })
        if mode == '辅助':
            manual_guides.append({
                'id': task.get('id'),
                'title': task.get('title'),
                'manual_action': f'当前宿主无法直接执行，请按原交付清单在具备 {pinned or ", ".join(missing)} 能力的环境中完成并回填核验。',
            })

    paused = False
    if mode == '严格' and blocked:
        paused = True
        executable = []
    elif mode == '智能':
        # Smart mode: if any blocking task exists, only run independent tasks that do not skip human gates
        if blocked:
            executable = [t for t in executable if t.get('independent') and not t.get('skips_approval')]
    elif mode == '辅助':
        # Assist mode: only non-engineering / manual guidance when capabilities missing
        executable = [t for t in executable if t.get('independent')]

    return {
        'mode': mode,
        'paused': paused,
        'project_id': project_state.get('project_id'),
        'delivery_requirements': delivery_reqs,
        'do_not_repeat': do_not_repeat,
        'executable_tasks': executable,
        'blocked_tasks': blocked,
        'manual_guides': manual_guides,
    }


def select_plugin_tool(
    task: dict,
    candidates: list[dict],
    authorized_external: bool = False,
) -> dict:
    """00-4: Filter and rank tools; never silently replace user-specified tools or bypass external/cost approval."""
    pinned = task.get('user_specified_tool')
    need_ref = bool(task.get('need_ref_image'))
    expected_fmt = str(task.get('expected_format', '')).lower()

    def eligible(tool: dict) -> tuple[bool, str]:
        if need_ref and not tool.get('supports_ref_image'):
            return False, '不支持带原图参考输入'
        outputs = [str(o).lower() for o in tool.get('outputs', [])]
        if expected_fmt and expected_fmt not in outputs:
            return False, f'不支持目标输出格式 {expected_fmt}'
        if (not tool.get('local', True) or tool.get('extra_cost', False)) and not authorized_external:
            return False, '涉及外部发送或新增费用，需先取得用户授权'
        return True, ''

    if pinned:
        matched = [t for t in candidates if t.get('name') == pinned]
        if not matched:
            return {
                'ok': False,
                'action': 'ask_user',
                'selected': None,
                'reason': f'用户明确指定的工具 {pinned} 当前不可用，禁止静默替换，请询问用户。',
            }
        ok, why = eligible(matched[0])
        if not ok:
            return {
                'ok': False,
                'action': 'ask_user',
                'selected': None,
                'reason': f'用户指定工具 {pinned} 不满足当前要求：{why}',
            }
        return {'ok': True, 'action': 'use', 'selected': pinned, 'reason': '沿用用户明确指定工具'}

    valid = []
    rejected = []
    for t in candidates:
        ok, why = eligible(t)
        if ok:
            valid.append(t)
        else:
            rejected.append({'name': t.get('name'), 'reason': why})

    if not valid:
        return {
            'ok': False,
            'action': 'ask_user',
            'selected': None,
            'rejected': rejected,
            'reason': '无满足条件且在已授权范围内的工具，需先说明原因或申请授权。',
        }

    # Priority: verified in current project > local & no extra cost > name order
    valid.sort(
        key=lambda t: (
            0 if t.get('verified_in_project') else 1,
            0 if (t.get('local', True) and not t.get('extra_cost', False)) else 1,
            str(t.get('name', '')),
        )
    )
    chosen = valid[0]['name']
    return {
        'ok': True,
        'action': 'use',
        'selected': chosen,
        'rejected': rejected,
        'reason': '按项目已验证与本地无新增费用优先选定工具。',
    }


def verify_tool_output_format(expected_format: str, actual_path: str, declared_layered: bool = False) -> dict:
    """00-4: Reject plugins that claim PSD/layered output but return flat PNG/JPG."""
    exp = expected_format.lower().lstrip('.')
    ext = Path(actual_path).suffix.lower().lstrip('.')
    if exp != ext:
        return {
            'ok': False,
            'reason': f'产物格式不符：期望 .{exp}，实际返回 .{ext}（声称分层={declared_layered}），禁止判为完成。',
        }
    return {'ok': True, 'reason': f'产物扩展名符合 .{exp}（仍须按真实文件结构复开核验）'}


def handle_tool_timeout(task_status: str, output_exists: bool, billable: bool = False) -> dict:
    """00-4 / 02: On timeout, check state & output first; never blindly resubmit billable or uncertain writes."""
    if task_status == 'running':
        return {'action': 'wait', 'resubmit': False, 'reason': '任务仍在执行，等待完成，禁止重复提交。'}
    if output_exists:
        return {'action': 'verify_and_reuse', 'resubmit': False, 'reason': '已有输出文件，先核验并复用，禁止重复执行。'}
    if task_status == 'failed_confirmed' and not billable:
        return {'action': 'controlled_retry', 'resubmit': True, 'reason': '已确认失败且无扣费或覆盖风险，允许受控重试。'}
    return {
        'action': 'hold_and_verify',
        'resubmit': False,
        'reason': '状态不明或存在扣费/覆盖风险，保留现场待核实，禁止自动重放。',
    }


def save_checkpoint(project_root: Path | str, state: dict) -> dict:
    """00-5: Atomically save structured archive JSON (keeping previous snapshot) and matching handover MD."""
    root = Path(project_root).resolve()
    mgmt = root / '00_项目管理'
    mgmt.mkdir(parents=True, exist_ok=True)

    archive_path = mgmt / '项目档案.json'
    prev_path = mgmt / '项目档案.prev.json'
    handover_path = mgmt / '交接说明.md'

    if archive_path.is_file():
        shutil.copy2(archive_path, prev_path)

    version = state.get('version', 1)
    tmp_json = mgmt / f'.archive_{os.getpid()}.tmp'
    tmp_json.write_text(json.dumps(state, ensure_ascii=False, indent=2), 'utf-8')
    os.replace(tmp_json, archive_path)

    lines = [
        f"# 项目交接说明（{state.get('project_id', '未命名')}）",
        '',
        f"- 版本：v{version}",
        f"- 下一步：{state.get('next_step', '待定')}",
        f"- 禁止重做：{', '.join(state.get('do_not_repeat', [])) or '无'}",
        '',
        '## 文件状态',
    ]
    for f in state.get('files', []):
        lines.append(f"- `{f.get('relpath')}` | 状态：{f.get('status')} | 阶段：{f.get('stage')} | SHA-256：`{f.get('sha256')}`")
    tmp_md = mgmt / f'.handover_{os.getpid()}.tmp'
    tmp_md.write_text('\n'.join(lines) + '\n', 'utf-8')
    os.replace(tmp_md, handover_path)

    return {
        'version': version,
        'archive_json': str(archive_path),
        'previous_snapshot': str(prev_path) if prev_path.is_file() else None,
        'handover_md': str(handover_path),
    }


def load_and_verify_checkpoint(project_root: Path | str) -> dict:
    """00-5: Verify real files, SHA-256 integrity, missing links, and saved-but-unverified artifacts on handover."""
    root = Path(project_root).resolve()
    archive_path = root / '00_项目管理/项目档案.json'
    if not archive_path.is_file():
        return {'ok': False, 'errors': ['缺少 00_项目管理/项目档案.json']}

    state = json.loads(archive_path.read_text('utf-8-sig'))
    verified_passed: list[str] = []
    pending_reopen: list[str] = []
    modified_passed: list[str] = []
    missing_files: list[str] = []
    missing_links: list[str] = []
    errors: list[str] = []

    for entry in state.get('files', []):
        rel = str(entry.get('relpath', ''))
        status = str(entry.get('status', ''))
        expected_sha = str(entry.get('sha256', '')).upper()
        fp = (root / rel).resolve()
        if not fp.is_relative_to(root):
            errors.append(f'越界文件路径：{rel}')
            continue
        if not fp.is_file():
            missing_files.append(rel)
            errors.append(f'缺少登记文件：{rel}')
            continue
        actual_sha = _sha256_file(fp)
        if status == '已通过':
            if expected_sha and actual_sha != expected_sha:
                modified_passed.append(rel)
                errors.append(f'已通过文件被改动（保留原通过记录并暂停受影响任务，不得沿用旧验收）：{rel}')
            else:
                verified_passed.append(rel)
        elif '待复开' in status or status == '已保存':
            pending_reopen.append(rel)

    for link_rel in state.get('linked_assets', []):
        lp = (root / link_rel).resolve()
        if not lp.is_relative_to(root) or not lp.is_file():
            missing_links.append(link_rel)

    return {
        'ok': not errors and not missing_links,
        'version': state.get('version'),
        'verified_passed': verified_passed,
        'pending_reopen': pending_reopen,
        'modified_passed_files': modified_passed,
        'missing_files': missing_files,
        'missing_links': missing_links,
        'do_not_repeat': list(state.get('do_not_repeat', [])),
        'next_step': state.get('next_step'),
        'errors': errors,
    }


def export_migration_package(project_root: Path | str, out_dir: Path | str) -> dict:
    """00-5: Export portable project files while stripping secrets, tokens, venvs, and caches."""
    src = Path(project_root).resolve()
    dst = Path(out_dir).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    included: list[str] = []
    excluded: list[str] = []

    for p in sorted(src.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(src).as_posix()
        parts = set(p.relative_to(src).parts)
        lower_name = p.name.lower()
        if parts & SKIP_MIGRATION_DIRS or any(pat in lower_name for pat in SECRET_NAME_PATTERNS):
            excluded.append(rel)
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
        included.append(rel)

    manifest = {
        'included_files': included,
        'excluded_files': excluded,
        'note': '已排除密钥、凭据、本机虚拟环境及缓存；原始规范库仅按版本核对不随包外发。',
    }
    (dst / 'migration_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf-8')
    return manifest


def plan_environment_remediation(
    task_scope: str,
    required_tools: list[str],
    inventory: dict,
    mode: str = 'Check',
) -> dict:
    """01-1 / 01-2 / 01-4: Task-scoped remediation; separate relocate/diagnose from reinstall; Fetch never installs."""
    apps = inventory.get('apps', {})
    runtime = inventory.get('runtime', {})
    blocking: list[str] = []
    diagnose_conn: list[str] = []
    relocate: list[str] = []
    reinstall: list[str] = []
    install_actions: list[str] = []

    for tool in required_tools:
        if tool == 'PDF':
            if not runtime.get('ok'):
                blocking.append('Runtime(PDF依赖)')
                if mode in ('Fetch', 'Apply'):
                    install_actions.append('Runtime')
            continue
        info = apps.get(tool, {'state': 'missing'})
        st = info.get('state', 'missing')
        if st == 'detected':
            if not info.get('connected', True):
                diagnose_conn.append(tool)
                blocking.append(f'{tool}(已安装待连接验证)')
        elif st == 'registered_only':
            relocate.append(tool)
            blocking.append(f'{tool}(仅注册记录，需重新定位)')
        else:
            reinstall.append(tool)
            blocking.append(f'{tool}(缺失)')
            if mode in ('Fetch', 'Apply'):
                install_actions.append(tool)

    return {
        'task_scope': task_scope,
        'mode': mode,
        'blocking_items': blocking,
        'diagnose_connection': diagnose_conn,
        'relocate_candidates': relocate,
        'reinstall_candidates': reinstall,
        'install_actions': install_actions,
        'allow_run_installer': mode == 'Apply',
    }


def verify_download_cache(file_path: Path | str, expected_sha256: str, source_url: str) -> dict:
    """01-3: Validate official source domain & SHA-256 before reusing cached artifact."""
    parsed = urlparse(source_url)
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or host not in ALLOWED_OFFICIAL_HOSTS:
        return {'ok': False, 'reused_cache': False, 'reason': f'来源域名不可信：{source_url}'}
    fp = Path(file_path)
    if not fp.is_file():
        return {'ok': False, 'reused_cache': False, 'reason': f'缓存文件不存在：{fp}'}
    actual = _sha256_file(fp).lower()
    if actual != expected_sha256.lower():
        return {'ok': False, 'reused_cache': False, 'reason': f'缓存摘要不符（可能损坏）：{actual} != {expected_sha256.lower()}'}
    return {'ok': True, 'reused_cache': True, 'reason': '官方来源与 SHA-256 校验通过，直接复用缓存。'}


def decide_retry_action(error_category: str, attempt: int, max_attempts: int = 2) -> dict:
    """01-5: Distinguish retryable errors, user-action-required, and bounded stop+rollback."""
    if error_category in ('license_required', 'login_required', 'access_denied', 'reboot_required'):
        return {'action': 'wait_user', 'reason': f'{error_category} 需人工处理，禁止盲目重试或强关软件。'}
    if error_category in ('incompatible', 'hash_mismatch', 'untrusted_source'):
        return {'action': 'stop_and_rollback', 'reason': f'不可重试错误 {error_category}，停止该项并回滚本次变更。'}
    if attempt < max_attempts:
        return {'action': 'retry', 'reason': f'可重试错误 {error_category}（第 {attempt}/{max_attempts} 次）。'}
    return {'action': 'stop_and_rollback', 'reason': f'同因错误 {error_category} 已达重试上限（{max_attempts}），停止并回滚安全变更。'}


def build_app_capability_record(
    app: str,
    version: str,
    installed: bool,
    connected: bool,
    readable: bool,
    writable: bool,
    reopen_verified: bool,
    compat_formats: dict[str, str] | None = None,
) -> dict:
    """02: Layered capability record; reading doc name != writable, primary write != compat reopen verified."""
    return {
        'app': app,
        'version': version,
        'installed': installed,
        'connected': connected,
        'readable': readable,
        'writable': writable,
        'reopen_verified': reopen_verified,
        'can_produce_deliverable': bool(installed and connected and writable and reopen_verified),
        'compat_formats': dict(compat_formats or {}),
    }


def create_work_order(
    project_id: str,
    sku: str,
    part: str,
    side: str,
    process: str,
    version: int,
    deliverable_id: str,
    input_sha256: str,
    target_format: str,
) -> dict:
    """08-1: Structured work order bound to project/SKU/part/version/input SHA-256."""
    raw = f'{project_id}|{sku}|{part}|{side}|{process}|v{version}|{deliverable_id}|{input_sha256[:12]}'
    task_id = 'WO-' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12].upper()
    return {
        'task_id': task_id,
        'project_id': project_id,
        'sku': sku,
        'part': part,
        'side': side,
        'process': process,
        'version': version,
        'deliverable_id': deliverable_id,
        'input_sha256': input_sha256.upper(),
        'target_format': target_format.lower(),
    }


def verify_cross_app_handoff(
    source_app: str,
    target_app: str,
    unit: str,
    origin: str,
    scale: str,
    color_profile: str,
    layer_mapping: dict,
    compared_against_master: bool,
    conversion_chain: list[str] | None = None,
) -> dict:
    """08-2: Enforce metadata completeness and single-master comparison to avoid chained drift."""
    errors: list[str] = []
    if not unit or unit.lower() not in ('mm', 'millimeter'):
        errors.append(f'跨软件工程交接单位须为 mm，当前为：{unit or "缺失"}')
    if not origin or not scale:
        errors.append('缺少原点或比例声明')
    if not color_profile:
        errors.append('缺少色彩配置（ICC/CMYK）声明')
    if not layer_mapping:
        errors.append('缺少图层映射表')
    if not compared_against_master:
        errors.append('多软件转换须按同一母版比对，禁止仅靠链式转换放行')
    if conversion_chain and len(conversion_chain) > 2 and not compared_against_master:
        errors.append(f'检测到长链式格式转换（{" -> ".join(conversion_chain)}），易产生累计误差')
    return {
        'ok': not errors,
        'source_app': source_app,
        'target_app': target_app,
        'errors': errors,
    }


def guard_concurrent_write(
    current_confirmed_version: int,
    incoming_task_version: int,
    active_writers: list[str],
    requester: str,
    target_relpath: str,
) -> dict:
    """08-3: Block stale late tasks from overwriting newer confirmed versions & isolate concurrent writers."""
    if incoming_task_version < current_confirmed_version:
        return {
            'allow_overwrite': False,
            'action': 'reject_and_quarantine',
            'reason': 'stale_task_version',
            'target_relpath': target_relpath,
            'message': f'旧版本任务（v{incoming_task_version}）迟到，禁止覆盖当前已确认版本（v{current_confirmed_version}）。',
        }
    others = [w for w in active_writers if w != requester]
    if others:
        stem = Path(target_relpath).stem
        suffix = Path(target_relpath).suffix
        conflict_path = str(Path(target_relpath).with_name(f'{stem}_conflict_{requester}{suffix}')).replace('\\', '/')
        return {
            'allow_overwrite': False,
            'action': 'save_as_conflict_copy',
            'reason': 'concurrent_writer_detected',
            'conflict_path': conflict_path,
            'message': f'检测到并发写入者 {", ".join(others)}，另存冲突副本 {conflict_path} 避免互相覆盖。',
        }
    return {
        'allow_overwrite': True,
        'action': 'commit',
        'reason': 'version_matched_and_exclusive',
        'target_relpath': target_relpath,
    }

"""Step 08 final approved output & knowledge/case vault injection.
Python 3.11+ stdlib only; never writes into assets/设计资源库."""
from pathlib import Path
from xml.etree import ElementTree as ET
import datetime, hashlib, json, os, re, shutil, tempfile, zipfile
import check_flow, route, scope

import production
VAULT_VERSION = '0.8'
VAULT_CATEGORIES = ('已通过案例', '失败反例', '工厂限定规则')


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _safe_slug(name):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', '_', str(name or '未命名项目')).strip('._')
    return (s[:40] or '未命名项目')


def _next_case_id(entries, prefix='CASE'):
    pat = re.compile(rf'^{re.escape(prefix)}-(\d+)$')
    nums = [int(m[1]) for e in entries if (m := pat.match(str(e.get('案例编号') or e.get('编号') or '')))]
    return f'{prefix}-{max(nums, default=0) + 1:03d}'


def _ensure_outside_lib(path, label):
    if path is not None and route._inside(path, scope.LIB):
        raise ValueError(f'禁止将{label}写入设计资源库原件目录，请使用库外独立路径')


def _atomic_write_text(path: Path, text: str, keep_prev: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if keep_prev and path.is_file():
        prev = path.with_name(path.stem + '.prev' + path.suffix)
        shutil.copy2(path, prev)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    tmp.write_text(text, 'utf8')
    os.replace(tmp, path)


def _load_vault_index(vault_dir):
    idx_file = Path(vault_dir) / '资料库索引.json'
    if idx_file.is_file():
        data = json.loads(idx_file.read_text('utf-8-sig'))
        data.setdefault('案例列表', [])
        data.setdefault('失败反例', [])
        data.setdefault('工厂限定规则', [])
        return data
    return {
        '版本': VAULT_VERSION,
        '说明': '文创工程工作室独立资料库索引（与 assets/设计资源库 严格隔离，分列已通过案例、失败反例与工厂限定规则）。',
        '案例列表': [],
        '失败反例': [],
        '工厂限定规则': [],
    }


def _publish_fingerprint(feedback_data, selfcheck_data, file_hashes):
    payload = {
        '项目': feedback_data.get('项目'),
        '选定编号': feedback_data.get('选定编号'),
        '检查轮次': int(feedback_data.get('检查轮次', 1)),
        '自检摘要': feedback_data.get('自检摘要') or production.digest(selfcheck_data),
        '文件SHA256': dict(sorted((file_hashes or {}).items())),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def unpack_and_verify_archive(zip_path, expected_hashes, required_links=None):
    """21-2: Unpack archive to an isolated temp dir, re-hash all files, verify relative links and reopen key formats."""
    zp = Path(zip_path)
    errors = []
    verified_files = []
    if not zp.is_file():
        return {'ok': False, 'errors': [f'交付压缩包不存在：{zp}'], 'verified_files': []}

    with tempfile.TemporaryDirectory() as td_str:
        td = Path(td_str).resolve()
        try:
            with zipfile.ZipFile(zp, 'r') as z:
                names = [n for n in z.namelist() if not n.endswith('/')]
                for member in names:
                    target = (td / member).resolve()
                    if not target.is_relative_to(td):
                        errors.append(f'压缩包内含越界路径：{member}')
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(member, 'r') as src, target.open('wb') as dst:
                        shutil.copyfileobj(src, dst)
        except Exception as exc:
            return {'ok': False, 'errors': [f'压缩包解包失败：{exc}'], 'verified_files': []}

        actual_map = {}
        for p in sorted(td.rglob('*')):
            if p.is_file():
                rel = p.relative_to(td).as_posix()
                actual_map[rel] = _sha256(p)

        exp_norm = {str(k).replace('\\', '/'): str(v).lower() for k, v in (expected_hashes or {}).items()}
        if set(actual_map) != set(exp_norm):
            missing = sorted(set(exp_norm) - set(actual_map))
            extra = sorted(set(actual_map) - set(exp_norm))
            if missing:
                errors.append(f'解包缺少文件：{", ".join(missing)}')
            if extra:
                errors.append(f'解包出现清单外文件：{", ".join(extra)}')

        for rel, exp_h in exp_norm.items():
            act_h = actual_map.get(rel)
            if act_h is None:
                continue
            if act_h.lower() != exp_h:
                errors.append(f'解包文件摘要不符：{rel}')
                continue
            fp = td / rel
            ext = fp.suffix.lower()
            if ext == '.pdf':
                try:
                    from pypdf import PdfReader
                    reader = PdfReader(str(fp))
                    if len(reader.pages) < 1:
                        errors.append(f'PDF 复开无页面：{rel}')
                except Exception as exc:
                    errors.append(f'PDF 复开失败（{rel}）：{exc}')
            elif ext == '.svg':
                try:
                    root = ET.fromstring(fp.read_bytes())
                    for elem in root.iter():
                        for attr in ('href', '{http://www.w3.org/1999/xlink}href'):
                            ref = elem.attrib.get(attr, '')
                            if ref and not ref.startswith(('data:', 'http://', 'https://', '#')):
                                linked = (fp.parent / ref).resolve()
                                if not linked.is_relative_to(td) or not linked.is_file():
                                    errors.append(f'SVG 相对链接资源丢失（{rel} -> {ref}）')
                except Exception as exc:
                    errors.append(f'SVG 复开解析失败（{rel}）：{exc}')
            elif ext in ('.png', '.jpg', '.jpeg'):
                try:
                    from PIL import Image
                    with Image.open(fp) as im:
                        im.verify()
                except Exception as exc:
                    errors.append(f'图片复开失败（{rel}）：{exc}')
            verified_files.append(rel)

        for link in (required_links or []):
            rel_link = str(link).replace('\\', '/')
            lp = (td / rel_link).resolve()
            if not lp.is_relative_to(td) or not lp.is_file():
                errors.append(f'压缩包缺少必需链接资源：{rel_link}')

    return {
        'ok': not errors,
        'file_count': len(verified_files),
        'verified_files': verified_files,
        'errors': errors,
    }


def _render_vault_catalog(vault_index):
    def safe(x):
        return str(x).replace('|', '｜').replace('\n', ' ')

    lines = [
        '# 文创已通过成果资料库目录',
        '',
        f"共收录 **{len(vault_index.get('案例列表', []))}** 个经用户检查「通过」的正式案例、"
        f"**{len(vault_index.get('失败反例', []))}** 条失败反例、"
        f"**{len(vault_index.get('工厂限定规则', []))}** 条工厂限定规则。",
        '',
        '| 案例编号 | 项目名称 | 产品品类 | 选定方案 | 交付文件数 | 注入时间 | 归档目录 |',
        '| --- | --- | --- | --- | --- | --- | --- |',
    ]
    for c in vault_index.get('案例列表', []):
        lines.append(
            '| ' + ' | '.join([
                safe(c.get('案例编号', '')),
                safe(c.get('项目', '')),
                safe(c.get('产品', '')),
                safe(c.get('选定编号') or '无'),
                str(c.get('交付文件数', 0)),
                safe(c.get('注入时间', '')),
                safe(c.get('相对目录', '')),
            ]) + ' |'
        )
    return '\n'.join(lines) + '\n'


def _render_final_report(record):
    def safe(x):
        return str(x).replace('|', '｜').replace('\n', ' ')

    cn_nums = ['一', '二', '三', '四', '五', '六']
    sec_i = 0

    def heading(title):
        nonlocal sec_i
        label = cn_nums[sec_i] if sec_i < len(cn_nums) else str(sec_i + 1)
        sec_i += 1
        return f'## {label}、{title}'

    lines = [
        f"# {safe(record['项目'])} · 最终通过成果报告",
        '',
        f"- **案例编号（资料库）**：`{safe(record['资料库注入']['案例编号'])}`",
        f"- **产品品类**：{safe(record['产品'])}",
        f"- **选定方案**：{safe(record['选定编号'] or '无')}",
        f"- **自检结论**：{safe(record['自检结论'])}",
        f"- **用户检查结论**：**{safe(record['用户检查结论'])}**（第 {record['通过轮次']} 轮通过）",
        f"- **发布与注入时间**：{safe(record['发布时间'])}",
    ]
    if record.get('用户意见'):
        lines.append(f"- **用户通过意见**：{safe(record['用户意见'])}")
    lines += ['', heading('交付物清单与校验值'), '']
    if record['交付文件']:
        lines += ['| 相对路径 | 大小（字节） | SHA-256（前 16 位） |', '| --- | --- | --- |']
        for f in record['交付文件']:
            lines.append(f"| `{safe(f['路径'])}` | {f['字节']} | `{f['sha256'][:16]}` |")
    else:
        lines.append('- 本次为无交付文件目录的策划/方案级通过归档。')
    if record.get('最终交付包'):
        lines += ['', f"- **本地正式交付包**：`{safe(record['最终交付包']['路径'])}`（SHA-256：`{record['最终交付包']['sha256']}`）"]
    if record.get('专业网站校验网址'):
        lines += ['', heading('专业网站校验网址记录'), '']
        for mod, urls in record['专业网站校验网址'].items():
            for u in urls:
                lines.append(f'- **{safe(mod)}**：{safe(u)}')
    if record.get('历史记录'):
        lines += ['', heading('检查与返工历史'), '']
        for h in record['历史记录']:
            extra = f"，方式：{h['处理方式']} → 定位：{h['重新定位']}" if h.get('重新定位') else ''
            lines.append(f"- 第 {h['轮次']} 轮：{h['结论']}{extra}" + (f"（{safe(h['意见'])}）" if h.get('意见') else ''))
    lines += [
        '',
        heading('资料库注入结果'),
        '',
        f"- **资料库目录**：`{safe(record['资料库注入']['资料库目录'])}`",
        f"- **案例归档目录**：`{safe(record['资料库注入']['归档目录'])}`",
        f"- **资料库索引**：`{safe(record['资料库注入']['索引路径'])}`",
    ]
    if record['资料库注入'].get('同步规范编号'):
        lines.append(f"- **同步至扩展索引新编号**：`{'`、`'.join(record['资料库注入']['同步规范编号'])}`")
    lines += ['', heading('边界说明'), '']
    lines.extend(f'- {safe(b)}' for b in record['边界说明'])
    return '\n'.join(lines) + '\n'


def publish_and_inject(
    feedback_data,
    out_dir,
    vault_dir,
    project_data=None,
    selfcheck_data=None,
    deliver_dir=None,
    sync_index_out=None,
    sync_index_base=None,
    spec_summary='',
    required_links=None,
):
    """Step 08: Export approved final deliverables with unpack verification, idempotent dedup,
    and atomic staging so interrupted writes never corrupt previous outputs or vault."""
    if not isinstance(feedback_data, dict):
        raise ValueError('检查流转数据格式无效')
    if feedback_data.get('用户检查结论') != '通过':
        raise ValueError(
            f"仅允许输出并注入用户检查「通过」的结果；当前结论为「{feedback_data.get('用户检查结论') or '未知'}」，请先完成返工与复核。"
        )
    if feedback_data.get('需要继续询问'):
        raise ValueError('当前检查流转仍处于待用户决策状态，禁止发布或注入资料库')

    out = Path(out_dir)
    vault = Path(vault_dir)
    _ensure_outside_lib(out, '最终输出目录')
    _ensure_outside_lib(vault, '成果资料库目录')
    _ensure_outside_lib(sync_index_out, '扩展规范索引')
    if out.exists():
        raise FileExistsError(f'输出目录已存在，请使用新目录避免覆盖：{out}')

    resolved_deliver = None
    if deliver_dir is not None:
        resolved_deliver = Path(deliver_dir)
    elif isinstance(selfcheck_data, dict) and (selfcheck_data.get('交付文件预检') or {}).get('交付根目录'):
        resolved_deliver = Path(selfcheck_data['交付文件预检']['交付根目录'])
    if resolved_deliver is not None:
        _ensure_outside_lib(resolved_deliver, '交付目录')

    if not project_data or not selfcheck_data or not resolved_deliver:
        raise ValueError('发布须提供项目、自检报告和实际交付目录')
    if feedback_data.get('自检摘要') != production.digest(selfcheck_data) or selfcheck_data.get('项目摘要') != production.digest(project_data):
        raise ValueError('项目、自检和审批版本不一致')
    if any(feedback_data.get(k) != selfcheck_data.get(k) for k in ('项目', '选定编号', '检查轮次', '自检结论')):
        raise ValueError('审批与选定方案或轮次不符')
    scanned = check_flow.approved_scan(selfcheck_data, resolved_deliver)
    deliver_base = Path(scanned['交付根目录'])
    if any(p and route._inside(p, deliver_base) for p in (out, vault, sync_index_out)):
        raise ValueError('输出和资料库须在交付区外')
    deliver_files = [{'路径': rel, '字节': (deliver_base / rel).stat().st_size, 'sha256': h} for rel, h in scanned['文件SHA256'].items()]

    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    project_name = feedback_data.get('项目') or (project_data or {}).get('项目') or '文创项目'
    product = feedback_data.get('产品') or ((project_data or {}).get('参数', {}).get('产品', {}).get('值', '')) or '待确认'
    selected_id = feedback_data.get('选定编号') or (project_data or {}).get('选定编号')
    urls = (selfcheck_data or {}).get('专业网站校验网址', {})
    fingerprint = _publish_fingerprint(feedback_data, selfcheck_data, scanned['文件SHA256'])

    # Stage everything in an isolated sibling dir first; commit atomically on full verification.
    out.parent.mkdir(parents=True, exist_ok=True)
    stage_out = Path(tempfile.mkdtemp(prefix='.publish_stage_', dir=str(out.parent)))
    stage_case = None
    try:
        zip_name = f'正式交付_{stamp}.zip'
        stage_zip = stage_out / zip_name
        check_flow.checked_zip(deliver_base, stage_zip, scanned['文件SHA256'])

        # 21-2 Mandatory unpack & reopen verification before committing
        unpack_res = unpack_and_verify_archive(stage_zip, scanned['文件SHA256'], required_links=required_links)
        if not unpack_res.get('ok'):
            raise ValueError('交付压缩包解包复核未通过：' + '；'.join(unpack_res.get('errors', [])))

        final_zip_path = out / zip_name
        final_zip_info = {'路径': str(final_zip_path), '文件名': zip_name, 'sha256': _sha256(stage_zip), '文件数': len(deliver_files)}

        vault.mkdir(parents=True, exist_ok=True)
        vault_index = _load_vault_index(vault)
        entries = vault_index.setdefault('案例列表', [])

        # 21-2 Idempotency check: identical version must not allocate a duplicate CASE ID or overwrite existing archive
        existing = next((e for e in entries if e.get('发布指纹') == fingerprint), None)
        is_duplicate = existing is not None
        if is_duplicate:
            case_id = existing['案例编号']
            rel_case_dir = existing['相对目录']
            case_dir = vault / rel_case_dir
            synced_spec_ids = list(existing.get('同步规范编号', []))
        else:
            case_id = _next_case_id(entries, 'CASE')
            rel_case_dir = f"案例/{case_id}_{_safe_slug(project_name)}"
            case_dir = vault / rel_case_dir
            case_dir.parent.mkdir(parents=True, exist_ok=True)
            stage_case = Path(tempfile.mkdtemp(prefix='.case_stage_', dir=str(case_dir.parent)))

            if deliver_files:
                files_dest = stage_case / '交付文件'
                for item in deliver_files:
                    dst_f = files_dest / item['路径']
                    dst_f.parent.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(stage_zip) as archive, archive.open(item['路径']) as src, dst_f.open('xb') as dst:
                        shutil.copyfileobj(src, dst)
            shutil.copy2(stage_zip, stage_case / zip_name)

            synced_spec_ids = []
            if sync_index_out is not None:
                rule_text = str(spec_summary or '').strip()
                if not rule_text:
                    chosen_plan = None
                    if project_data and selected_id:
                        chosen_plan = next((a for a in project_data.get('方案', []) if a.get('编号') == selected_id), None)
                    parts = []
                    if chosen_plan:
                        parts.append(f"已验证工艺：{chosen_plan.get('工艺', '')}")
                        if chosen_plan.get('验证'):
                            parts.append(f"验证要点：{chosen_plan['验证']}")
                    if feedback_data.get('用户意见'):
                        parts.append(f"通过备注：{feedback_data['用户意见']}")
                    rule_text = '；'.join(p for p in parts if p) or f'已通过用户检查的 {product} 正式案例规范参考（见资料库 {case_id}）。'
                first_url = ''
                for mod_urls in urls.values():
                    if mod_urls:
                        first_url = mod_urls[0]
                        break
                spec_entry = {
                    '品类': product,
                    '关键词': [product],
                    '规则要点': rule_text,
                    '来源类型': '已通过案例',
                    '依据': f'成果资料库 · {case_id}（{project_name}）',
                    '网址': first_url,
                    '类别': 'T4',
                }
                sync_res = route.reindex(index_path=sync_index_base, spec_entries=spec_entry, out_path=sync_index_out)
                synced_spec_ids = sync_res['新增编号']

        vault_meta = {
            '案例编号': case_id,
            '资料库目录': str(vault),
            '归档目录': str(case_dir),
            '相对目录': rel_case_dir,
            '索引路径': str(vault / '资料库索引.json'),
            '同步规范编号': synced_spec_ids,
            '发布指纹': fingerprint,
            '重复发布已去重': is_duplicate,
        }

        params_summary = {}
        if isinstance(project_data, dict):
            for k, v in project_data.get('参数', {}).items():
                if isinstance(v, dict) and v.get('状态') not in ('待确认', '不适用'):
                    params_summary[k] = v.get('值')

        record = {
            '版本': VAULT_VERSION,
            '发布时间': now_str,
            '项目': project_name,
            '产品': product,
            '选定编号': selected_id,
            '通过轮次': int(feedback_data.get('检查轮次', 1)),
            '自检结论': feedback_data.get('自检结论', (selfcheck_data or {}).get('自检结论', '未知')),
            '用户检查结论': '通过',
            '用户意见': feedback_data.get('用户意见', ''),
            '关键参数': params_summary,
            '风格摘要': (project_data or {}).get('风格', {}),
            '专业网站校验网址': urls,
            '交付文件': deliver_files,
            '已排除项': (scanned or {}).get('已跳过文件', []),
            '最终交付包': final_zip_info,
            '解包复核': unpack_res,
            '历史记录': feedback_data.get('历史记录', []),
            '资料库注入': vault_meta,
            '边界说明': [
                '仅用户检查结论为「通过」的结果允许发布并注入成果资料库。',
                '成果资料库与插件内置的 assets/设计资源库 严格隔离，原件目录始终仅保留用户授权的两份原始规范文件。',
                '已自动排除含「参考」「禁止投产」、敏感凭据及脚本/临时文件，并在发布前完成独立解包与摘要复核；实际投产仍以工厂原版与实物签样为准。',
            ],
        }

        report_md = _render_final_report(record)
        record_json = json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)

        (stage_out / '最终成果清单.json').write_text(record_json, 'utf8')
        (stage_out / '最终成果报告.md').write_text(report_md, 'utf8')

        if not is_duplicate and stage_case is not None:
            (stage_case / '成果档案.json').write_text(record_json, 'utf8')
            (stage_case / '成果说明.md').write_text(report_md, 'utf8')
            if project_data is not None:
                (stage_case / '项目快照.json').write_text(
                    json.dumps(project_data, ensure_ascii=False, indent=2, allow_nan=False), 'utf8'
                )
            os.replace(stage_case, case_dir)
            stage_case = None

            entries.append({
                '案例编号': case_id,
                '发布指纹': fingerprint,
                '项目': project_name,
                '产品': product,
                '选定编号': selected_id,
                '通过轮次': record['通过轮次'],
                '注入时间': now_str,
                '交付文件数': len(deliver_files),
                '相对目录': rel_case_dir,
                '关键参数': params_summary,
                '专业网站校验网址': urls,
                '同步规范编号': synced_spec_ids,
            })
            _atomic_write_text(
                vault / '资料库索引.json',
                json.dumps(vault_index, ensure_ascii=False, indent=2, allow_nan=False),
                keep_prev=True,
            )
            _atomic_write_text(vault / '资料库目录.md', _render_vault_catalog(vault_index))

        os.replace(stage_out, out)
        stage_out = None
        return record
    finally:
        if stage_out is not None and stage_out.exists():
            shutil.rmtree(stage_out, ignore_errors=True)
        if stage_case is not None and stage_case.exists():
            shutil.rmtree(stage_case, ignore_errors=True)


def record_vault_entry(vault_dir, category, entry):
    """21-3: Store failure counterexamples or factory-scoped rules separately from approved cases.

    Factory-scoped rules are never auto-promoted to universal standards.
    """
    if category not in ('失败反例', '工厂限定规则'):
        raise ValueError('category 仅支持「失败反例」或「工厂限定规则」')
    vault = Path(vault_dir)
    _ensure_outside_lib(vault, '独立资料库')
    vault.mkdir(parents=True, exist_ok=True)
    idx = _load_vault_index(vault)
    bucket = idx.setdefault(category, [])
    prefix = 'FAIL' if category == '失败反例' else 'FACT'
    rec_id = _next_case_id(bucket, prefix)
    item = dict(entry or {})
    item['编号'] = rec_id
    item['类别'] = category
    item['记录时间'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    if category == '失败反例':
        for req in ('现象', '复现条件', '修复及验证'):
            if not str(item.get(req, '')).strip():
                raise ValueError(f'失败反例缺少必填字段：{req}')
        item['原因已查证'] = bool(item.get('原因已查证', False))
    else:
        item['自动升级为通用标准'] = False
        if not str(item.get('适用范围', '')).strip():
            item['适用范围'] = '仅限本厂/本项目，不自动作为通用标准'
    bucket.append(item)
    _atomic_write_text(
        vault / '资料库索引.json',
        json.dumps(idx, ensure_ascii=False, indent=2, allow_nan=False),
        keep_prev=True,
    )
    _atomic_write_text(vault / '资料库目录.md', _render_vault_catalog(idx))
    return item


def query_vault(vault_dir, keyword='', category='已通过案例'):
    """Search separated vault categories (已通过案例 / 失败反例 / 工厂限定规则)."""
    idx = _load_vault_index(vault_dir)
    key = '案例列表' if category == '已通过案例' else category
    cases = idx.get(key, [])
    kw = str(keyword or '').strip().casefold()
    if not kw:
        return cases
    hits = []
    for c in cases:
        hay = json.dumps(c, ensure_ascii=False).casefold()
        if kw in hay:
            hits.append(c)
    return hits

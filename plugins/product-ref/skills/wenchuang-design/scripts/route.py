"""Step 06 execution router (S1-S5 gates, T1-T7 task routing) and S4 external reindexing. Python 3.11+ stdlib only."""
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import copy, hashlib, json, re
import scope, production, engineering

DEFAULT_INDEX = Path(__file__).resolve().parents[1] / 'references' / '资源索引.json'
IMAGE_MODES = ('本地工作流', 'Agent 自带生图功能', '其他生图 AI 的 API', '用户直接上传图片', '其他')
MODEL_DELIVERABLES = engineering.MODEL_LEVELS
VALID_SPEC_SOURCES = ('专业网站', '用户补充', '资源库新增原件', 'Wiki', '已通过案例')
VALID_TASK_TYPES = ('T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7')
S4_ITEMS = {'专项覆盖', '未索引资源', '新增资源待复核'}
T3_PARTS = (
    '独立工艺版', '逐层雕刻刀线', '镂空连接细节', '明信片主体及雕刻刀线',
    '九宫格纸卡刀线与整片胶片', '袋身矢量图和分色版', '折页与对位',
    '末层雕刻', '侧面与粘口', '打孔穿绳位置',
)
T4_PARTS = (
    '金属冰箱贴', '亚克力冰箱贴', '木制冰箱贴', '亚克力钥匙扣',
    '毛绒文创', '商务配饰', '伞面与配件', '扇面刀模', '丝巾印花', '竹木拼图',
)
T6_PARTS = (
    '悬浮盒外套刀版', '挂头、连接处与圆孔', '卡头', '木贴包装', '卡套 PDF 与配件参考图',
)
FACTORY_TEMPLATE_ITEMS = {'卡头刀版', '包装刀版', '折扇刀模'}


def is_valid_url(url):
    if not isinstance(url, str) or not url.strip():
        return False
    p = urlparse(url.strip())
    return p.scheme in ('http', 'https') and bool(p.netloc) and '.' in p.netloc


def _inside(path, folder):
    p = Path(path).resolve()
    f = Path(folder).resolve()
    return p == f or f in p.parents


def load_index(path=None):
    target = Path(path) if path else DEFAULT_INDEX
    return json.loads(target.read_text('utf-8-sig'))


def _next_id(items, prefix):
    pat = re.compile(rf'^{re.escape(prefix)}-(\d+)$')
    nums = []
    for item in items:
        m = pat.match(str(item.get('编号', '')))
        if m:
            nums.append(int(m[1]))
    return f'{prefix}-{max(nums, default=0) + 1:03d}'


def inspect_file(filepath):
    p = Path(filepath)
    data = p.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    ext = p.suffix.lower().lstrip('.') or 'file'
    summary = f'{len(data)} 字节'
    if ext == 'docx':
        try:
            with ZipFile(p) as z:
                ps = [''.join(t.text or '' for t in node.findall('.//{*}t')).strip()
                      for node in ET.fromstring(z.read('word/document.xml')).findall('.//{*}p')]
            summary = f'Word 文档，共 {len([x for x in ps if x])} 条非空段落（需人工复核规则）'
        except Exception:
            summary = 'Word 文档（OOXML 解析失败，需人工核查）'
    elif ext == 'pptx':
        try:
            with ZipFile(p) as z:
                slides = [n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)]
                pics = sum(len(ET.fromstring(z.read(n)).findall('.//{*}pic')) for n in slides)
            summary = f'PPT 演示，共 {len(slides)} 页、{pics} 张图片（需人工读图复核）'
        except Exception:
            summary = 'PPT 演示（OOXML 解析失败，需人工核查）'
    return {'文件名': p.name, 'sha256': digest, '类型': ext, '摘要': summary}


def reindex(lib_dir=scope.LIB, index_path=None, spec_entries=None, out_path=None):
    """S4 external reindexing: scan library files and/or register uncovered product specs with new IDs."""
    lib_dir = Path(lib_dir)
    if not lib_dir.is_dir():
        raise ValueError(f'资源库目录不存在：{lib_dir}')
    if out_path is not None and (_inside(out_path, lib_dir) or _inside(out_path, scope.LIB)):
        raise ValueError('禁止将索引文件写入设计资源库目录，请在库外路径输出')

    idx = copy.deepcopy(load_index(index_path))
    idx.setdefault('版本', '0.5')
    idx.setdefault('原件', [])
    idx.setdefault('专项规范', [])

    new_ids = []
    changes = []

    current_files = {}
    for p in sorted(lib_dir.iterdir(), key=lambda x: x.name):
        if p.name.startswith('~$') or p.name in scope.IGNORED_META or not p.is_file():
            continue
        if p.is_symlink():
            raise ValueError(f'资源库不允许符号链接：{p.name}')
        current_files[p.name] = inspect_file(p)

    # Track latest active record per filename
    active_by_name = {}
    for entry in idx['原件']:
        if entry.get('状态') != '已变更_旧版':
            active_by_name[entry.get('文件名')] = entry

    for name, info in current_files.items():
        existing = active_by_name.get(name)
        if existing is None:
            new_id = _next_id(idx['原件'], 'LIB')
            rec = {
                '编号': new_id,
                '文件名': name,
                'sha256': info['sha256'],
                '类型': info['类型'],
                '状态': '待复核读图',
                '摘要': info['摘要'],
            }
            idx['原件'].append(rec)
            new_ids.append(new_id)
            changes.append({'动作': '新增原件索引', '编号': new_id, '对象': name, '说明': '已分配新编号，须人工读图并补充适用条件后改为已索引。'})
        elif existing.get('sha256') != info['sha256']:
            old_id = existing.get('编号', '')
            existing['状态'] = '已变更_旧版'
            new_id = _next_id(idx['原件'], 'LIB')
            rec = {
                '编号': new_id,
                '取代编号': old_id,
                '文件名': name,
                'sha256': info['sha256'],
                '类型': info['类型'],
                '状态': '原件变更_待复核',
                '摘要': info['摘要'],
            }
            idx['原件'].append(rec)
            new_ids.append(new_id)
            changes.append({'动作': '原件变更重索引', '编号': new_id, '对象': name, '说明': f'原件哈希已变化（原编号 {old_id}），已分配新编号，须重新读图并核对规则。'})

    for name, entry in active_by_name.items():
        if name not in current_files and entry.get('状态') != '原件缺失':
            entry['状态'] = '原件缺失'
            changes.append({'动作': '原件缺失标记', '编号': entry.get('编号', ''), '对象': name, '说明': '目录中未找到该原件。'})

    if spec_entries is not None:
        items = [spec_entries] if isinstance(spec_entries, dict) else list(spec_entries)
        for item in items:
            if not isinstance(item, dict):
                raise ValueError('新增专项规范必须为 JSON 对象或对象数组')
            category = str(item.get('品类', '')).strip()
            keywords = [str(k).strip() for k in item.get('关键词', []) if str(k).strip()]
            rules = str(item.get('规则要点', '')).strip()
            src_type = str(item.get('来源类型', '')).strip()
            basis = str(item.get('依据', '')).strip() or src_type
            url = str(item.get('网址', '')).strip()
            task_type = str(item.get('类别', 'T4')).strip().upper()
            if not category or not keywords or not rules:
                raise ValueError('新增专项规范缺少必填字段：品类、关键词或规则要点')
            if src_type not in VALID_SPEC_SOURCES:
                raise ValueError(f'不支持的来源类型：{src_type}，可选：{"、".join(VALID_SPEC_SOURCES)}')
            if src_type == '专业网站' and not is_valid_url(url):
                raise ValueError('专业网站来源必须提供真实可信的有效网址（http:// 或 https://）')
            if url and not is_valid_url(url):
                raise ValueError(f'网址格式无效：{url}')
            if task_type not in VALID_TASK_TYPES:
                raise ValueError(f'不支持的制作类别：{task_type}')
            new_id = _next_id(idx['专项规范'], 'SPEC')
            rec = {
                '编号': new_id,
                '品类': category,
                '关键词': keywords,
                '来源类型': src_type,
                '依据': basis,
                '网址': url,
                '规则要点': rules,
                '类别': task_type,
            }
            idx['专项规范'].append(rec)
            new_ids.append(new_id)
            changes.append({'动作': '新增专项规范索引', '编号': new_id, '对象': category, '说明': f'来源：{src_type}' + (f'（{url}）' if url else '')})

    if out_path is not None:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('x', encoding='utf8') as f:
            json.dump(idx, f, ensure_ascii=False, indent=2)

    return {'索引': idx, '新增编号': new_ids, '变更记录': changes}


def conflict_options(check_item):
    """Generate concrete user resolution options for an S2 conflict or risk item."""
    name = check_item.get('项目', '')
    if name == '工艺线宽':
        return [
            '选项 A：将烫金/活版/压凹最细线条加粗至大于 0.2 mm 后重核',
            '选项 B：取消特种工艺版，改为普通四色印刷',
            '选项 C：由使用者给出其他工艺调整方案',
        ]
    if name == '最窄刀线':
        return [
            '选项 A：将雕刻/镂空刀线加宽至 ≥ 0.6 mm 后重核',
            '选项 B：合并过近区域或取消局部过细雕刻，改为纯印刷表现',
            '选项 C：由使用者提供工厂实测允许的新刀线标准',
        ]
    if name == '刀线间隔':
        return [
            '选项 A：调整九宫格刀线间隔至 ≥ 5 mm',
            '选项 B：改用非九宫格结构版式',
            '选项 C：由使用者给出调整后的刀版方案',
        ]
    if name == '印色数':
        return [
            '选项 A：减色至 ≤ 2 种印色，继续采用无纺布丝印',
            '选项 B：改用淋膜胶印（支持四色印刷）',
            '选项 C：更换袋身材质或其他印刷工艺',
        ]
    if name == '成品尺寸':
        return [
            '选项 A：将成品净尺寸缩至规范上限内（如 ≤ 105 × 165 mm）',
            '选项 B：保持当前尺寸走非标定制，由使用者补充工厂可行性确认',
            '选项 C：更换更适配当前尺寸的产品品类',
        ]
    if name in ('包装净空', '开窗边距'):
        return [
            '选项 A：改用更大规格悬浮盒（如 11 cm）或采用背板加外包装方案',
            '选项 B：缩小主体尺寸或调整开窗边距至 ≥ 15 mm',
            '选项 C：取消悬浮盒包装或用实物打样验证后由使用者确认',
        ]
    if name in ('挂钩高度', '连接处宽度', '圆形挂孔直径'):
        return [
            '选项 A：按挂钩盒限值修正尺寸（挂钩高度 ≤ 80 mm、连接处宽 ≥ 10 mm、圆孔直径 ≥ 8 mm）',
            '选项 B：改用其他包装盒型',
            '选项 C：由使用者提供工厂已确认的非标刀版',
        ]
    return [
        '选项 A：以当前冲突项中的第一口径为准，更新项目参数后重核',
        '选项 B：以当前冲突项中的另一口径为准，更新项目参数后重核',
        '选项 C：由使用者给出全新口径或修改方案',
    ]


def evaluate_gates(d, chosen=None, custom_index=None, db=None):
    """Evaluate S1-S5 pre-execution gates from Step 05 scope output."""
    plans = d.get('方案', [])
    selected_id = chosen if chosen is not None else d.get('选定编号')
    plan = None
    if selected_id is not None:
        matched = [a for a in plans if a.get('编号') == selected_id]
        if len(matched) != 1:
            raise ValueError(f'无法定位所选方案：{selected_id}')
        plan = matched[0]

    report = scope.compare(d, plan, db=db, custom_index=custom_index)
    gates = []

    # S1: Unselected plan
    if plans and selected_id is None:
        gates.append({
            '编号': 'S1',
            '名称': '尚未选定方案',
            '阻塞': True,
            '说明': '当前项目尚未选定最终方向，备选方案不能叠加执行。',
            '处理方式': '由使用者提出新方案（或明确选定最终方案），写回项目文件后重新进行结构校验与设计资源库比对，再进入后续步骤。',
            '备选方案': [a.get('编号') for a in plans],
        })

    # S2: Hard conflicts or risks
    s2_items = []
    seen_s2 = set()
    for c in report.get('参数核对', []):
        if c.get('结果') in ('冲突', '风险'):
            key = (c.get('项目'), c.get('说明'))
            if key not in seen_s2:
                seen_s2.add(key)
                s2_items.append({
                    '项目': c.get('项目'),
                    '级别': c.get('结果'),
                    '说明': c.get('说明'),
                    '依据': c.get('依据'),
                    '解决选项': conflict_options(c),
                })
    if s2_items:
        gates.append({
            '编号': 'S2',
            '名称': '存在硬性冲突或风险',
            '阻塞': True,
            '说明': f'共发现 {len(s2_items)} 项规范冲突或风险，禁止静默改稿。',
            '处理方式': '直接询问使用者如何解决，并提供下方可选解决选项；使用者确认后更新参数并重跑校验与比对。',
            '明细': s2_items,
        })

    # S3: Pending items / missing factory originals / differences (excluding S4 items)
    s3_items = []
    for c in report.get('参数核对', []):
        if c.get('结果') in ('待确认', '差异') and c.get('项目') not in S4_ITEMS:
            is_factory = c.get('项目') in FACTORY_TEMPLATE_ITEMS
            s3_items.append({
                '项目': c.get('项目'),
                '级别': c.get('结果'),
                '说明': c.get('说明'),
                '依据': c.get('依据'),
                '建议途径': '优先由使用者提供工厂原版刀模，或从真实可信的专业网站查证对应标准并标注网址' if is_factory else '从真实可信的专业网站查证确认（标注网址），或由使用者直接给出方案',
            })
    if s3_items:
        gates.append({
            '编号': 'S3',
            '名称': '存在待确认项、缺原件或差异',
            '阻塞': True,
            '说明': f'共发现 {len(s3_items)} 项待确认信息、缺失工厂原版或口径差异。',
            '处理方式': '从专业网站查证确认（来源须真实可信并标注网址），或由使用者直接给出方案/原件，回填后复核。',
            '明细': s3_items,
        })

    # S4: Missing specialty coverage or unindexed / pending-review library files
    s4_items = []
    for c in report.get('参数核对', []):
        if c.get('项目') in S4_ITEMS:
            action = (
                '运行 design.py reindex 扫描设计资源库分配新原件编号（LIB-xxx），并人工读图复核适用条件'
                if c.get('项目') in ('未索引资源', '新增资源待复核')
                else '先通过专业网站（标注真实网址）或使用者补充该品类规范，再运行 design.py reindex --spec 在库外登记并分配新专项编号（SPEC-xxx）'
            )
            s4_items.append({
                '项目': c.get('项目'),
                '说明': c.get('说明'),
                '依据': c.get('依据'),
                '重索引动作': action,
            })
    if s4_items:
        gates.append({
            '编号': 'S4',
            '名称': '无专项覆盖或存在未索引资源',
            '阻塞': True,
            '说明': f'共发现 {len(s4_items)} 项资源索引缺口或新增未复核文件。',
            '处理方式': '执行库外重新索引并分配新编号（原件编号 LIB-xxx / 专项规范编号 SPEC-xxx），保持设计资源库目录只存授权原件，完成后重跑比对。',
            '明细': s4_items,
        })

    # S5: Direct pass when S1-S4 are all clear
    if not gates:
        gates.append({
            '编号': 'S5',
            '名称': '条件齐备，直接放行',
            '阻塞': False,
            '说明': '方案已选定且无规范冲突、缺件或索引缺口。',
            '处理方式': '直接放行，按下方 T1–T7 执行路由进入下一步制作。',
        })

    passed = not any(g['阻塞'] for g in gates)
    return {
        '选定编号': selected_id,
        '放行状态': '直接放行' if passed else '待处理后放行',
        '命中门禁': [g['编号'] for g in gates],
        '门禁详情': gates,
        '方案': plan,
        '比对结果': report,
    }


def route_tasks(d, gate_result, context=None, custom_index=None):
    """Build T1-T7 execution tasks strictly following user-defined workflow rules."""
    ctx = production.normalize(context)
    report = gate_result['比对结果']
    plan = gate_result['方案']
    params = d.get('参数', {})
    rows = report.get('制作项', [])
    parts = {r.get('制作部分', '') for r in rows}

    def pval(k):
        v = params.get(k, {})
        return v.get('值', '') if v.get('状态') not in ('有冲突', '不适用') else ''

    product = scope.positive(pval('产品'))
    process = scope.positive(pval('工艺')) + ' ' + scope.positive((plan or {}).get('工艺', ''))
    pack = scope.positive(pval('包装'))
    fmt = scope.positive(pval('交付格式')).upper()

    custom_types = set()
    if custom_index:
        matched_ids = {ev.get('位置', '').replace('扩展索引 · ', '') for ev in report.get('证据', []) if str(ev.get('位置', '')).startswith('扩展索引 · ')}
        for sp in custom_index.get('专项规范', []):
            if sp.get('编号') in matched_ids and sp.get('类别') in VALID_TASK_TYPES:
                custom_types.add(sp['类别'])

    has_t5 = (
        '高精度白模' in parts
        or 'T5' in custom_types
        or bool(re.search(r'建模|白模', product + ' ' + process, re.I))
        or 'OBJ' in fmt
        or pval('建模') == '是'
    )
    has_t2 = (
        any(r.get('制作部分') == '印刷图层' and r.get('类别') == '规范' for r in rows)
        or '出血与安全区' in parts
        or 'T2' in custom_types
    )
    has_t3 = any(p in parts for p in T3_PARTS) or 'T3' in custom_types
    has_t4 = any(p in parts for p in T4_PARTS) or 'T4' in custom_types
    has_t6 = any(p in parts for p in T6_PARTS) or bool(pack.strip()) or 'T6' in custom_types
    has_t1 = (
        (has_t2 or has_t3 or has_t4 or 'T1' in custom_types or (plan is not None and not has_t5))
        and ctx.get('有成品图') is not True
    )

    tasks = []

    if has_t1:
        img_mode = ctx.get('出图方式')
        t1_note = '（若 T2 已确认有成品图，可跳过本步）' if (has_t2 and ctx.get('有成品图') is None) else ''
        tasks.append({
            '编号': 'T1',
            '名称': '画面插画与主视觉创作',
            '状态': ('已选出图方式，待生图并在 PS 抠图分层' if img_mode else '待询问用户出图方式') + t1_note,
            '当前出图方式': img_mode or '待询问用户',
            '可选出图方式': list(IMAGE_MODES),
            '执行步骤': [
                '1. 询问用户以何种方式出图（本地工作流 / Agent 自带生图功能 / 其他生图 AI 的 API / 用户直接上传图片 / 其他）。',
                '2. 根据用户回复拉取或衔接对应工具并生成（或接收）图片。',
                '3. 得到图片结果后，在 Photoshop（PS）内完成抠图和分层，输出分层 PSD。',
            ],
            '涉及软件': ['生图工具（按用户选择）', 'Photoshop'],
        })

    if has_t2:
        has_art = ctx.get('有成品图')
        if has_art is True:
            art_state = '有成品图'
            t2_steps = [
                '1. 确认已有成品图，跳过生图询问。',
                '2. 严格按项目参数与规范要求，在各对应软件中独立进行操作并出稿（CMYK、单黑 K100、文字转曲、半透明转位图、独立红色出血线、CDR 默认 20 版/工厂低版本或 PDF）。',
            ]
        elif has_art is False:
            art_state = '无成品图'
            t2_steps = [
                '1. 先同 T1 询问出图方式（本地工作流 / Agent 自带生图功能 / 其他生图 AI 的 API / 用户直接上传图片 / 其他），拉取对应工具生成图片并在 PS 内抠图分层。',
                '2. 生成后再按照项目参数与规范要求，在各对应软件中独立进行操作并出稿（不混用软件导出链路，严格遵守 CMYK、单黑 K100、文字转曲与出血规范）。',
            ]
        else:
            art_state = '待询问用户有无成品图'
            t2_steps = [
                '1. 先确认当前是否已有成品图。',
                '2. 若无成品图：先走 T1 出图流程（询问出图方式 → 拉取工具生图 → PS 抠图分层），再由各软件独立操作并出稿。',
                '3. 若有成品图：直接按要求由各软件独立操作并出稿。',
            ]
        t2_rules = [r for r in rows if r.get('制作部分') in ('交付文件', '设计图和分层源文件', '印刷图层', '出血与安全区', '条码', '印刷画面和成品轮廓', '袋身图案', '杯身图案展开')]
        tasks.append({
            '编号': 'T2',
            '名称': '常规 2D 平面印刷与排版',
            '状态': art_state,
            '有无成品图': has_art,
            '执行步骤': t2_steps,
            '命中的规范依据': [{'制作部分': r['制作部分'], '要求': r['规范或动作'], '依据': r['依据']} for r in t2_rules],
            '涉及软件': ['Photoshop（位图处理）', 'CorelDRAW（默认 20 版 / 印刷出稿）', 'Illustrator（按需矢量协作，注意转 CDR 校验）'],
        })

    if has_t3:
        req3 = ctx.get('T3独立要求')
        if isinstance(req3, str) and req3.strip():
            t3_branch = '按用户独立要求制作'
            t3_steps = [
                f'1. 采用用户给出的独立要求：{req3.strip()}。',
                '2. 按要求制作独立工艺版或精密雕刻/模切刀线。',
                '3. 最终校验以真实可信的专业网站标准为主，并明确标注校验所依据的网站网址（URL）。',
            ]
        elif req3 is False:
            t3_branch = '无独立要求，按专业网站 + Wiki + 设计资源库制作'
            t3_steps = [
                '1. 确认用户无独立要求。',
                '2. 综合真实可信的专业网站、Wiki 与设计资源库规范制作独立工艺版/精密刀线。',
                '3. 最终校验以真实可信的专业网站为主，并在校验记录中完整标注该网站网址（URL）。',
            ]
        else:
            t3_branch = '待询问用户有无独立要求'
            t3_steps = [
                '1. 先询问用户对特种工艺版或雕刻/模切刀线有无独立要求。',
                '2. 若有：请用户给出具体要求并严格按该要求制作。',
                '3. 若无：综合专业网站、Wiki 及设计资源库要求进行制作。',
                '4. 最终校验一律以真实可信的专业网站为主，并强制标注该网站网址（URL）。',
            ]
        t3_rules = [r for r in rows if r.get('制作部分') in T3_PARTS or r.get('类别') == '扩展索引']
        tasks.append({
            '编号': 'T3',
            '名称': '特种工艺版与精密雕刻/模切刀线',
            '状态': t3_branch,
            '校验原则': '最终校验以专业网站为主，来源必须真实可信，并标注对应网址（URL）。',
            '执行步骤': t3_steps,
            '命中的规范依据': [{'制作部分': r['制作部分'], '要求': r['规范或动作'], '依据': r['依据']} for r in t3_rules],
            '涉及软件': ['CorelDRAW', 'Illustrator'],
        })

    if has_t4:
        req4 = ctx.get('T4独立要求')
        if isinstance(req4, str) and req4.strip():
            t4_branch = '按用户独立要求制作'
            t4_steps = [
                f'1. 采用用户给出的独立要求：{req4.strip()}。',
                '2. 按要求制作多层级结构/立体配件分解工程图与配件标注。',
                '3. 最终校验以真实可信的专业网站标准为主，并明确标注校验所依据的网站网址（URL）。',
            ]
        elif req4 is False:
            t4_branch = '无独立要求，按专业网站 + Wiki + 设计资源库制作'
            t4_steps = [
                '1. 确认用户无独立要求。',
                '2. 综合真实可信的专业网站、Wiki 与设计资源库要求制作多层级分解工程图与零件清单。',
                '3. 最终校验以真实可信的专业网站为主，并在校验记录中完整标注该网站网址（URL）。',
            ]
        else:
            t4_branch = '待询问用户有无独立要求'
            t4_steps = [
                '1. 先询问用户对多层级结构与立体配件工程图有无独立要求。',
                '2. 若有：请用户给出具体要求并严格按该要求制作。',
                '3. 若无：综合专业网站、Wiki 及设计资源库要求进行制作。',
                '4. 最终校验一律以真实可信的专业网站为主，并强制标注该网站网址（URL）。',
            ]
        t4_rules = [r for r in rows if r.get('制作部分') in T4_PARTS or r.get('类别') == '扩展索引']
        tasks.append({
            '编号': 'T4',
            '名称': '多层级结构与立体配件工程图',
            '状态': t4_branch,
            '校验原则': '最终校验以专业网站为主，来源必须真实可信，并标注对应网址（URL）。',
            '执行步骤': t4_steps,
            '命中的规范依据': [{'制作部分': r['制作部分'], '要求': r['规范或动作'], '依据': r['依据']} for r in t4_rules],
            '涉及软件': ['CorelDRAW', 'Illustrator', '演示与工程示意汇总（宿主 HTML / Python 渲染或本机 PowerPoint 核查）'],
        })

    if has_t5:
        is_complex = ctx.get('结构圆润或复杂')
        model_req = str(ctx.get('建模交付要求') or '').strip()
        img_mode = ctx.get('出图方式')
        prod_info = ' '.join(str(params.get(k, {}).get('值', '')) for k in ('产品', '工艺', '材质', '交付格式', '形状'))
        is_food_mold = bool(ctx.get('食品制模')) or bool(re.search(r'食品模具|糕点模|硅胶软模|压制模具|翻模母样|茶砖|冰糕|制模', prod_info))
        view_only = model_req in ('仅交视图', '正侧背视图', '仅交三视图') and not is_food_mold

        t5_steps = [
            f'1. 先走 T1 出图步骤（当前方式：{img_mode or "待询问用户：本地工作流 / Agent 自带生图功能 / 其他生图 AI 的 API / 用户直接上传图片 / 其他"}），生成效果图并核对同比例视图与关键截面，【不做后续 PS 抠图与分层】。',
            '2. 按 06-1 交付目标（概念展示 / 正侧背视图 / 可编辑白模 / 材质模型 / 渲染展示 / 打样工程模型）锁定成果等级，严禁仅因结构复杂或圆润自动退化为只交三视图。',
        ]
        food_mold_route = None
        if view_only:
            t5_state = f'明确仅交视图：{model_req}'
            t5_steps += [
                '3. 用户明确仅要求正侧背视图：复用 T1 生图流程输出同比例多视图及必要截面后结束本分支。',
            ]
            t5_software = ['生图工具（按 T1 所选方式，无 PS）']
        elif is_food_mold:
            food_mold_route = engineering.route_food_mold(ctx)
            t5_state = f'食品制模（06-G）：{food_mold_route["状态"]}' + (f' → {food_mold_route["模具类型"]}' if food_mold_route.get('模具类型') else '')
            t5_steps += [
                '3. 先按 06-G-1 依工厂收件要求、成型与脱模方式判断用途（硅胶软模 / 硬质压制模具 / 翻模母样），条件不足或冲突时暂停选工具，不凭效果图猜定工艺。',
                '4. 外部图生模型按 06-G-3 保留原件导入 Blender，完成实尺校准与 L1/L2/L3 分级修复及白模确认；L3 严重偏离须暂停制模并返工。',
                '5. 按 06-G-2 沿退出方向核倒扣（优先保形，未获同意不得改形，模具分瓣不自动授权拆分糕点），再按 06-G-4/5/6 执行所选路线并按 06-G-7 独立记录数字检查、食品接触证明与实物试模。',
            ]
            t5_software = ['生图工具（参考视图）', 'Blender（本机独立后台脚本 + selfcheck OBJ 网格核验）', 'CAD/STEP 复核（按收件格式）']
        else:
            complexity_note = '复杂/圆润结构须补齐同比例多视图、关键截面与白模验收，不降低模型交付等级' if is_complex is True else '按确认目标建立实尺三维模型'
            t5_state = f'三维建模交付：{model_req or "待确认具体建模交付级别"}' + ('（复杂结构，不退化三视图）' if is_complex is True else '')
            t5_steps += [
                f'3. {complexity_note}；当前交付目标：{model_req or "待用户确认（可编辑白模 / 材质模型 / 渲染展示 / 打样工程模型）"}。',
                '4. 使用本机经环境助手核验的 Blender 后台脚本（`blender.exe --background --factory-startup --python <脚本>`）完成建模与渲染，输出约定格式（OBJ/BLEND/STEP）与渲染图；独立复开核实毫米实尺、部件数、网格流形与活动行程，每步留画面或数字证据。',
            ]
            t5_software = ['生图工具（按 T1 所选方式，无 PS）', 'Blender']

        t5_task = {
            '编号': 'T5',
            '名称': '3D 建模与白模 / 立体渲染',
            '状态': t5_state,
            '跳过PS': True,
            '结构圆润或复杂': is_complex,
            '可选出图方式': list(IMAGE_MODES),
            '建模交付选项': list(MODEL_DELIVERABLES),
            '仅在视图结束': view_only,
            '生成三视图后不再过问': False,
            '执行步骤': t5_steps,
            '涉及软件': t5_software,
        }
        if food_mold_route is not None:
            t5_task['食品制模分流'] = food_mold_route
        tasks.append(t5_task)

    if has_t6:
        has_tpl = ctx.get('有包装原版')
        if has_tpl is True:
            t6_state = '有工厂原版：按原版制作'
            t6_steps = ['1. 使用工厂提供的原版刀模，严格按原版尺寸、出血、压痕与净空制作包装/附件文件。']
        elif has_tpl is False:
            t6_state = '无工厂原版：前往专业网站查证'
            t6_steps = [
                '1. 当前缺少工厂原版，前往真实可信的专业网站查证对应包装规格与刀版规范，并标注来源网址（URL）。',
                '2. 按专业网站规范生成结构方案，并标注「非工厂实测原版，投产前需与厂方刀模核准」。',
            ]
        else:
            t6_state = '待确认有无工厂原版'
            t6_steps = [
                '1. 先确认是否已有工厂原版刀模。',
                '2. 若有原版：严格按原版制作。',
                '3. 若无原版：前往真实可信的专业网站查证包装标准/刀版规范并标注网址（URL）。',
            ]
        t6_rules = [r for r in rows if r.get('制作部分') in T6_PARTS]
        tasks.append({
            '编号': 'T6',
            '名称': '配套包装与附件制作',
            '状态': t6_state,
            '有无原版': has_tpl,
            '执行步骤': t6_steps,
            '命中的规范依据': [{'制作部分': r['制作部分'], '要求': r['规范或动作'], '依据': r['依据']} for r in t6_rules],
            '涉及软件': ['CorelDRAW', 'Illustrator'],
        })

    # T7: Always included as delivery, compliance & toolbox preflight/packaging stage
    t7_steps = []
    if '建筑审核对照图' in parts:
        t7_steps.append('附真实建筑实景对照照片，核对原有题字与顺序。')
    t7_steps += [
        '汇集最终设计图、分层源文件（PS/CDR/PDF/OBJ 等）与各环节专业网站校验网址记录。',
        '整合前期独立「文创工程工具箱」的预检能力（核对 PDF/SVG 成品宽高、出血框、CMYK/单黑、文字转曲、刀线闭合与工艺线宽）。',
        '整合前期独立「文创工程工具箱」的打包能力，生成本地待复核交付 ZIP 与预检报告（自动排除含「参考」「禁止投产」及临时文件）。',
    ]
    tasks.append({
        '编号': 'T7',
        '名称': '合规附带件与综合交付整理（整合工具箱预检与打包）',
        '状态': '自检通过后待用户核准',
        '执行步骤': [f'{i}. {s}' for i, s in enumerate(t7_steps, 1)],
        '涉及模块': ['文创工程工具箱 · 项目预检', '文创工程工具箱 · 交付区打包', '工程汇报与看板（宿主 HTML / Python 渲染或本机 PowerPoint 核查）'],
    })

    return tasks


def plan_route(d, chosen=None, custom_index=None, context=None, db=None):
    """Run full Step 06 orchestration: evaluate S1-S5 gates + build T1-T7 execution route."""
    gate = evaluate_gates(d, chosen=chosen, custom_index=custom_index, db=db)
    tasks = route_tasks(d, gate, context=context, custom_index=custom_index)
    profile = production.profile(d,tasks,gate['选定编号'],context)
    jobs = profile['生图任务']
    if jobs:
        for task in tasks:
            if task['编号']=='T2':
                task['执行步骤']=['仅成品主视觉可复用。完成分解、PS 分件与所需刀版核验后，按确认尺寸独立出印刷稿。']
            if task['编号'] in ('T3','T4','T6'):
                task['执行步骤'].append('按交付要求核验生图、实物配合及同版矢量，专业网址不能替代对图和试装。')
        first=next((a for a in tasks if a['编号']=='T1'),None)
        if first is None:
            first={'编号':'T1','可选出图方式':list(IMAGE_MODES)}
            tasks.insert(0,first)
        steps=['锁定原图、款号清单、零件与 D13 画面双清单、可复核的 L2 分层依据与禁止变化项；区分可见、被挡与未知区域。仅在前置放行后调用带参考图输入的生图工具。']
        if '分解图' in jobs:
            steps+=['先生成分解图并完成 8 项一致性核验，经用户确认最新版后再在 Photoshop 内按编号逐件抠图、蒙版、命名、关闭底图复装并验证替换与单显移动，保存分层 PSD；产品抠图与 D13 平面画稿分别验收。']
        if '刀版图' in jobs:
            steps+=['单独带图生成无透视白底刀版预览（工艺分层与已有厂模均不得免除该预览），标注外切、方向等要素并经用户确认；预览不作尺寸来源，须按厂模或核准实尺重建 1:1 母版并分层导出。']
        first.update({'名称':'原图对照与分件制作','状态':'须完成'+'、'.join(jobs)+'并提供核验记录','执行步骤':steps})
    return {
        '版本': '0.8',
        '项目': d.get('项目', '文创项目'),
        '产品': gate['比对结果']['产品'],
        '选定编号': gate['选定编号'],
        '放行状态': gate['放行状态'],
        '命中门禁': gate['命中门禁'],
        '门禁详情': gate['门禁详情'],
        '执行路由说明': (
            '前置门禁已全部通过（S5 直接放行），可直接按下方 T1–T7 任务单依次执行。'
            if gate['放行状态'] == '直接放行'
            else '当前存在前置门禁阻塞项，请先按上方 S1–S4 指引完成确认、修改或重索引；解除阻塞后按下方预演的 T1–T7 任务单执行。'
        ),
        '制作任务单': tasks,
        '交付要求':profile,
        '依据摘要': {
            '参数核对数': len(gate['比对结果']['参数核对']),
            '制作项数': len(gate['比对结果']['制作项']),
            '有专项示意': gate['比对结果']['有专项示意'],
            '未索引原件': gate['比对结果']['未索引'],
        },
        '跨Agent协同': {
            '支持协同': True,
            '说明': '本插件支持与其他 Agent 及宿主客户端能力协同使用（如联网检索查证专业网站、内置或外部生图工具/本地工作流、其他 MCP 服务、插件、技能与子 Agent 分工）。',
            '推荐协同环节': ['S3 / T3 / T4 / T6：协同联网查证真实可信的专业网站并标注网址', 'T1 / T2 / T5：协同宿主或外部生图工具、本地工作流与 3D 辅助工具', 'T7：协同其他交付与质检工具，成果回填本插件自检与独立资料库'],
            '协同边界': '外部协同不得修改或上传 assets/设计资源库 原件，所有交付与归档仍受本插件门禁与自检约束。',
        },
        '边界说明': [
            '本模块负责第 05 步之后的 S1–S5 门禁判定、S4 库外重新索引与新编号，以及 T1–T7 执行路由编排。',
            '生图由宿主或已连接的工作流执行。PS 分件脚本需在 Photoshop 中运行，实物打样及套准需复核。',
            '所有涉及专业网站查证或最终校验的环节，来源必须真实可信并完整标注网址（URL）。',
        ],
    }


def render_markdown(result):
    def safe(x):
        return str(x).replace('|', '｜').replace('\n', ' ')

    lines = [
        f"# {safe(result['项目'])} · 执行路由与门禁计划",
        '',
        f"- **产品**：{safe(result['产品'])}",
        f"- **选定方案**：{safe(result['选定编号'] or '未选定')}",
        f"- **放行状态**：**{safe(result['放行状态'])}**（命中：`{' / '.join(result['命中门禁'])}`）",
        '',
        '## 一、前置门禁判定（S1–S5）',
        '',
    ]
    for g in result['门禁详情']:
        flag = '阻塞' if g['阻塞'] else '放行'
        lines.append(f"### {g['编号']} · {safe(g['名称'])}（{flag}）")
        lines.append('')
        lines.append(f"- **说明**：{safe(g['说明'])}")
        lines.append(f"- **执行动作**：{safe(g['处理方式'])}")
        if g.get('备选方案'):
            lines.append(f"- **当前备选编号**：{'、'.join(g['备选方案'])}")
        for item in g.get('明细', []):
            if g['编号'] == 'S2':
                lines.append(f"- **[{item['级别']}] {safe(item['项目'])}**：{safe(item['说明'])}（{safe(item['依据'])}）")
                for opt in item.get('解决选项', []):
                    lines.append(f"  - {safe(opt)}")
            elif g['编号'] == 'S3':
                lines.append(f"- **[{item['级别']}] {safe(item['项目'])}**：{safe(item['说明'])}（{safe(item['依据'])}） → {safe(item['建议途径'])}")
            elif g['编号'] == 'S4':
                lines.append(f"- **{safe(item['项目'])}**：{safe(item['说明'])} → {safe(item['重索引动作'])}")
        lines.append('')

    lines += [
        '## 二、制作执行路由（T1–T7）',
        '',
        result['执行路由说明'],
        '',
    ]
    for t in result['制作任务单']:
        lines.append(f"### {t['编号']} · {safe(t['名称'])}")
        lines.append('')
        lines.append(f"- **当前状态**：{safe(t['状态'])}")
        if t.get('校验原则'):
            lines.append(f"- **校验原则**：{safe(t['校验原则'])}")
        for step in t.get('执行步骤', []):
            lines.append(f"- {safe(step)}")
        if t.get('命中的规范依据'):
            lines.append('- **命中依据**：' + '；'.join(f"{x['制作部分']}（{x['依据']}）" for x in t['命中的规范依据']))
        lines.append('')

    p=result['交付要求']
    lines += ['## 交付选择', '', '指定格式 '+str(p['指定格式']), '须交分层 PSD '+('是' if p['分层PSD'] else '否')]
    for name,prompt in p['生图任务'].items():
        lines += ['', '### '+name+' · 带图生成', '',prompt]
    if p['生图任务']:
        lines += ['','将核验模板另存到交付区外的核验目录，完成后通过 --proof 传入。禁止把生图预览直接当刀模。','']
    if result.get('跨Agent协同'):
        co = result['跨Agent协同']
        lines += [
            '## 三、跨 Agent 能力协同说明',
            '',
            f"- **协同支持**：{safe(co['说明'])}",
            f"- **协同边界**：{safe(co['协同边界'])}",
        ]
        for item in co.get('推荐协同环节', []):
            lines.append(f'- {safe(item)}')
        lines.append('')
    lines += ['## 四、当前版本边界', '']
    lines.extend(f'- {safe(b)}' for b in result['边界说明'])
    return '\n'.join(lines) + '\n'


def write_route(result, out):
    out = Path(out)
    if _inside(out, scope.LIB):
        raise ValueError('禁止将执行计划写入设计资源库目录，请在库外路径输出')
    out.mkdir(parents=True, exist_ok=False)
    if result['交付要求']['生图任务']:
        (out/'核验模板.json').write_text(json.dumps(production.template(result['交付要求']),ensure_ascii=False,indent=2),'utf8')
    if any(t['编号'] == 'T5' for t in result['制作任务单']):
        (out/'工程核验模板.json').write_text(json.dumps(production.engineering_template(result['制作任务单']),ensure_ascii=False,indent=2),'utf8')
    (out / '执行计划.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), 'utf8')
    (out / '执行计划.md').write_text(render_markdown(result), 'utf8')
    return out

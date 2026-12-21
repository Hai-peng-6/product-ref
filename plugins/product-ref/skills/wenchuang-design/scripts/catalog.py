"""Priority 04: Trusted external vault indexing (14-1..14-3), LIB-003 Excel 50-ID catalog parsing,
and delivery-first checklist before tool selection (15-1).

Python 3.11+, standard library only. Read-only on original library files; never uploads originals.
"""
import hashlib
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SS_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
NS = {'s': SS_NS}
VALID_ROLE_PREFIXES = {
    'LIB': '项目依据原件',
    'REF': '造型参考图',
    'DOC': '官方公开文件',
    'WEB': '技术参考网页',
}
DELIVERY_STATUSES = ('必交', '条件触发', '待确认', '不适用')
FORMAT_RELATIONS = ('单一', '并交', '任选', '待解释')
FORMATS = ('PDF', 'CDR', 'PSD', 'PSB', 'AI', 'DXF', 'SVG', 'OBJ', 'BLEND', 'FBX', 'STL',
           'PNG', 'JPG', 'JPEG', 'TIFF', 'TIF', 'WEBP', 'DOCX', 'PPTX', 'XLSX', 'EPS', 'STEP', 'STP', '3DM', 'GLB')
TOOL_FOR_FORMAT = {
    'PSD': 'Photoshop',
    'PSB': 'Photoshop',
    'AI': 'Illustrator',
    'EPS': 'Illustrator',
    'CDR': 'CorelDRAW',
    'PDF': 'Illustrator/CorelDRAW',
    'SVG': 'Illustrator/CorelDRAW',
    'DXF': 'Illustrator/CorelDRAW/CAD',
    'BLEND': 'Blender',
    'OBJ': 'Blender',
    'GLB': 'Blender',
    'STL': 'Blender',
    'STEP': 'CAD',
    'STP': 'CAD',
    '3DM': 'CAD',
    'PPTX': 'PowerPoint',
    'PNG': 'Photoshop/生图工具',
    'JPG': 'Photoshop/生图工具',
}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def _col_to_idx(col):
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - ord('A') + 1)
    return n


def _idx_to_col(idx):
    out = []
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        out.append(chr(ord('A') + rem))
    return ''.join(reversed(out))


# ---------------------------------------------------------------------------
# 14-1 & 14-3: Trusted External Vault Loader with SHA-256 & Strict Role Boundary
# ---------------------------------------------------------------------------
def load_trusted_vault(index_json_path):
    """Load and verify a portable trusted reference index (`资料索引.json`).

    Verifies SHA-256 & byte size of every local file relative to `relativeTo`.
    Strictly separates `LIB-*` (project spec originals) from `REF-*` (shape refs),
    `DOC-*` (official catalogs), `WEB-*` (web links), and navigation docs so none of the
    latter are miscounted as factory specifications.
    """
    idx_path = Path(index_json_path).resolve()
    require(idx_path.is_file(), f'外部可信资料索引不存在：{idx_path}')
    raw = json.loads(idx_path.read_text('utf-8-sig'))
    require(isinstance(raw, dict) and isinstance(raw.get('files'), list), '资料索引.json 结构无效')
    base_dir = (idx_path.parent / str(raw.get('relativeTo') or '..')).resolve()

    lib_specs = {}
    ref_images = {}
    official_docs = {}
    web_refs = {}
    all_files = []

    for item in raw['files']:
        require(isinstance(item, dict), '索引文件项须为对象')
        fid = str(item.get('id') or '').strip()
        rel = str(item.get('path') or '').strip()
        exp_sha = str(item.get('sha256') or '').strip().lower()
        exp_bytes = item.get('bytes')
        prefix = fid.split('-', 1)[0] if '-' in fid else ''
        require(prefix in ('LIB', 'REF', 'DOC'), f'不支持的资料文件编号前缀：{fid}')
        target = (base_dir / rel).resolve()
        require(target.is_file() and target.is_relative_to(base_dir), f'资料文件缺失或路径越界：{rel}')
        data_bytes = target.read_bytes()
        actual_sha = hashlib.sha256(data_bytes).hexdigest().lower()
        require(actual_sha == exp_sha, f'资料文件 {fid}（{rel}）SHA-256 校验不匹配，禁止继续使用')
        if type(exp_bytes) is int:
            require(len(data_bytes) == exp_bytes, f'资料文件 {fid}（{rel}）字节数与索引不符')

        entry = {
            'id': fid,
            'role': VALID_ROLE_PREFIXES[prefix],
            'is_factory_spec': prefix == 'LIB',
            'path': target,
            'rel_path': rel,
            'sha256': actual_sha,
            'bytes': len(data_bytes),
        }
        all_files.append(entry)
        if prefix == 'LIB':
            lib_specs[fid] = entry
        elif prefix == 'REF':
            ref_images[fid] = entry
        elif prefix == 'DOC':
            official_docs[fid] = entry

    for w in raw.get('web') or []:
        require(isinstance(w, dict), '索引网页项须为对象')
        wid = str(w.get('id') or '').strip()
        require(wid.startswith('WEB-'), f'网页参考编号须以 WEB- 开头：{wid}')
        web_refs[wid] = {
            **w,
            'role': VALID_ROLE_PREFIXES['WEB'],
            'is_factory_spec': False,
        }

    return {
        'date': raw.get('date', ''),
        'base_dir': base_dir,
        'index_path': idx_path,
        'lib_specs': lib_specs,
        'ref_images': ref_images,
        'official_docs': official_docs,
        'web_refs': web_refs,
        'files': all_files,
    }


def vault_to_scope_db(vault):
    """Bridge `load_trusted_vault` into the main scope/route flow.

    Verifies the trusted vault's authoritative docx/pptx originals (SHA-256 via scope.library)
    and returns the (ps, pages, extra) triple accepted by scope.compare/plan_route, so a
    SHA-verified external vault can serve the 比对 step without touching assets/设计资源库."""
    import scope as _scope
    lib = vault.get('lib_specs') or {}
    docx = next((e for e in lib.values() if Path(e['path']).suffix.lower() == '.docx'), None)
    require(docx is not None, '可信资料库缺少 LIB docx 原件，无法生成比对库')
    folder = Path(docx['path']).parent
    ps, pages, extra = _scope.library(folder)
    return ps, pages, extra


def classify_catalog_source(entry_id_or_name):
    """Classify an external resource to ensure nav markdown, web links, and REF images are never treated as factory specs."""
    s = str(entry_id_or_name or '').strip()
    if s.startswith('LIB-'):
        return {'类别': '项目依据原件', '计入厂规': True}
    if s.startswith('REF-'):
        return {'类别': '造型参考图', '计入厂规': False}
    if s.startswith('DOC-'):
        return {'类别': '官方公开文件', '计入厂规': False}
    if s.startswith('WEB-'):
        return {'类别': '技术参考网页', '计入厂规': False}
    if '导航' in s or s.lower().endswith('.md'):
        return {'类别': '资料库导航', '计入厂规': False}
    return {'类别': '未分类外部资料', '计入厂规': False}


# ---------------------------------------------------------------------------
# 14-1 & 14-2: LIB-003 Excel 50-ID Dynamic Parser & Multi-Row Matcher
# ---------------------------------------------------------------------------
def parse_excel_catalog(xlsx_path):
    """Parse LIB-003 Excel Sheet2 (first worksheet) using stdlib only.

    Expands merged cells (`B4:B15`, `C29:C30`, etc.), handles all 50 numbered products
    (rows 4-35 & 37-54), links row 30 (`F30='无'`) to row 29, marks rows 49-54 (empty F)
    as `待补结构与查证` (never '无要求'), and extracts general clauses D57-D63.
    """
    p = Path(xlsx_path)
    require(p.is_file() and p.suffix.lower() == '.xlsx', f'无效 Excel 文件：{p}')
    with ZipFile(p) as z:
        shared = []
        if 'xl/sharedStrings.xml' in z.namelist():
            root = ET.fromstring(z.read('xl/sharedStrings.xml'))
            for si in root.findall('s:si', NS):
                shared.append(''.join(t.text or '' for t in si.iter(f'{{{SS_NS}}}t')))
        wb = ET.fromstring(z.read('xl/workbook.xml'))
        sheet_names = [s.attrib.get('name', '') for s in wb.findall('.//s:sheet', NS)]
        # Locate Sheet2 (index 1 in workbook -> sheet1.xml)
        sheet_idx = sheet_names.index('Sheet2') + 1 if 'Sheet2' in sheet_names else 1
        ws = ET.fromstring(z.read(f'xl/worksheets/sheet{sheet_idx}.xml'))

    # Read raw cell grid
    grid = {}
    for row_el in ws.findall('.//s:sheetData/s:row', NS):
        rnum = int(row_el.attrib['r'])
        row_map = {}
        for c in row_el.findall('s:c', NS):
            col = re.match(r'[A-Z]+', c.attrib['r']).group(0)
            t = c.attrib.get('t')
            v = c.find('s:v', NS)
            is_el = c.find('s:is', NS)
            val = ''
            if t == 's' and v is not None:
                val = shared[int(v.text)]
            elif is_el is not None:
                val = ''.join(x.text or '' for x in is_el.iter(f'{{{SS_NS}}}t'))
            elif v is not None and v.text is not None:
                val = v.text
            row_map[col] = val.strip()
        if row_map:
            grid[rnum] = row_map

    # Expand merged cells so every row inherits merged series/product names & tracks parent row
    merge_parents = {}
    for m in ws.findall('.//s:mergeCell', NS):
        ref = m.attrib.get('ref', '')
        mm = re.fullmatch(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', ref)
        if not mm:
            continue
        c1, r1, c2, r2 = _col_to_idx(mm[1]), int(mm[2]), _col_to_idx(mm[3]), int(mm[4])
        top_val = grid.get(r1, {}).get(mm[1], '')
        for r in range(r1, r2 + 1):
            grid.setdefault(r, {})
            for ci in range(c1, c2 + 1):
                col = _idx_to_col(ci)
                if not grid[r].get(col):
                    grid[r][col] = top_val
                if r != r1:
                    merge_parents[(r, col)] = r1

    products = []
    general_clauses = {}
    for rnum in sorted(grid):
        row = grid[rnum]
        a_val = row.get('A', '').strip()
        if re.fullmatch(r'\d+', a_val):
            seq_no = int(a_val)
            series = row.get('B', '').strip()
            name = row.get('C', '').strip()
            info = row.get('E', '').strip()
            req_text = row.get('F', '').strip()
            linked_row = merge_parents.get((rnum, 'C'))
            if req_text == '无' and linked_row is not None:
                status = '与上行联动'
                note = f'F{rnum} 写“无”，因 C{linked_row}:C{rnum} 合并单元格与第 {linked_row} 行「{name}」联动，须沿用第 {linked_row} 行底座/配件协同要求'
            elif not req_text:
                status = '待补结构与查证'
                note = f'F{rnum} 留空，不可当作无要求；须补结构工艺、索取厂模或另查证'
            else:
                status = '有专项要求'
                note = ''
            products.append({
                '编号': seq_no,
                '行号': rnum,
                '系列': series,
                '品名': name,
                '产品信息': info,
                '工程文件要求': req_text,
                '处理状态': status,
                '联动行号': linked_row,
                '处理说明': note,
                '格式解析': parse_format_expression(req_text),
            })
        elif 57 <= rnum <= 63:
            general_clauses[f'D{rnum}'] = {
                '行号': rnum,
                '类别': a_val,
                '内容': row.get('D', '').strip(),
            }

    return {
        '产品数': len(products),
        '产品列表': products,
        '通用条款': general_clauses,
    }


def parse_format_expression(text):
    """15-1 format relation parser: distinguish 并交 (及/和/顿号/另交), 任选 (或), and 待解释 (ambiguous `/`)."""
    s = str(text or '')
    rx = r'(?<![A-Za-z])(' + '|'.join(FORMATS) + r')(?![A-Za-z])'
    hits = list(re.finditer(rx, s, re.I))
    if not hits:
        return {'关系': '待解释', '候选格式': [], '待确认': bool(s.strip())}
    found = []
    relations = set()
    for idx, m in enumerate(hits):
        fmt = m.group(1).upper()
        if fmt not in found:
            found.append(fmt)
        if idx > 0:
            gap = s[hits[idx - 1].end():m.start()].strip()
            if '/' in gap or '／' in gap:
                relations.add('待解释')
            elif re.search(r'或|二选一', gap):
                relations.add('任选')
            elif re.search(r'及|和|与|另交|、|\+|以及', gap):
                relations.add('并交')
    if '待解释' in relations:
        rel = '待解释'
    elif len(found) == 1:
        rel = '单一'
    elif '任选' in relations and '并交' not in relations:
        rel = '任选'
    elif '并交' in relations and '任选' not in relations:
        rel = '并交'
    else:
        rel = '并交' if len(found) > 1 and not relations else '待解释'
    return {'关系': rel, '候选格式': found, '待确认': rel == '待解释'}


def match_excel_rows(catalog_data, query_terms, user_specs=None):
    """14-2 multi-row matching by structure, material & process without overwriting confirmed user specs."""
    require(isinstance(catalog_data, dict) and isinstance(catalog_data.get('产品列表'), list), '无效 Excel 目录数据')
    terms = [str(t).strip() for t in (query_terms or []) if str(t).strip()]
    matched = []
    seen_rows = set()
    for term in terms:
        parts = [p for p in re.findall(r'磁吸|礼盒|翻盖|书型|内衬|亚克力|木制|金属|书签|徽章|标尺|冰箱贴|钥匙扣|帆布|束口|音乐盒|拼图|小夜灯|明信片|文牒|冰糕', term)]
        for row in catalog_data['产品列表']:
            hay = ' '.join([row['系列'], row['品名'], row['产品信息']])
            hit = (term in hay) or (len(parts) >= 2 and all(pt in hay for pt in parts))
            if hit and row['行号'] not in seen_rows:
                seen_rows.add(row['行号'])
                matched.append(row)
                # If this row is linked to an upper row (e.g. row 30 -> row 29), pull parent row too!
                if row['联动行号'] and row['联动行号'] not in seen_rows:
                    parent = next((x for x in catalog_data['产品列表'] if x['行号'] == row['联动行号']), None)
                    if parent:
                        seen_rows.add(parent['行号'])
                        matched.append(parent)

    conflicts = []
    user_specs = user_specs or {}
    if user_specs.get('尺寸mm'):
        u_sz = str(user_specs['尺寸mm'])
        for row in matched:
            if row['产品信息'] and '尺寸' in row['产品信息'] and u_sz not in row['产品信息']:
                conflicts.append({
                    '类型': '案例尺寸与用户规格差异',
                    '来源行号': row['行号'],
                    '品名': row['品名'],
                    '用户确认值': u_sz,
                    '案例示例': row['产品信息'],
                    '处理原则': '保留用户确认规格，案例参数不得静默覆盖',
                })

    pending_rows = [r for r in matched if r['处理状态'] == '待补结构与查证']
    return {
        '命中行数': len(matched),
        '命中行': matched,
        '通用条款': catalog_data.get('通用条款', {}),
        '冲突与差异': conflicts,
        '缺专项行': pending_rows,
    }


# ---------------------------------------------------------------------------
# 15-1: Delivery-First Checklist & Post-Confirmation Tool Selection Gate
# ---------------------------------------------------------------------------
def build_delivery_checklist(target_stage, skus, items, include_d13=True, confirmed=False):
    """Build a delivery-first checklist (15-1) before choosing production software."""
    require(target_stage in ('提案展示', '可编辑设计', '打样', '正式生产'),
            '15-1 设计目标须为 提案展示、可编辑设计、打样 或 正式生产')
    require(isinstance(skus, list) and len(skus) >= 1, '15-1 须至少包含 1 个款号')
    require(isinstance(items, list) and len(items) >= 1, '15-1 交付清单项不能为空')

    normalized = []
    d13_skus = set()
    ambiguous = []
    for it in items:
        require(isinstance(it, dict), '交付清单项须为对象')
        sku = str(it.get('款号') or '').strip()
        purpose = str(it.get('用途') or '').strip()
        status = str(it.get('状态') or '').strip()
        rel = str(it.get('格式关系') or '单一').strip()
        fmts = [str(f).upper() for f in (it.get('格式') or []) if str(f).strip()]
        basis = str(it.get('依据') or '').strip()
        require(sku and purpose and status in DELIVERY_STATUSES and rel in FORMAT_RELATIONS and basis,
                '15-1 清单项须写明款号、用途、状态、格式关系与依据 ' + str(it))
        if status == '必交' and rel == '待解释':
            ambiguous.append(f'{sku}·{purpose}（斜杠格式关系待解释，不得预设全交或任选）')
        if it.get('类型') == 'D13' or 'D13' in purpose:
            d13_skus.add(sku)
        normalized.append({
            '款号': sku,
            '部件': str(it.get('部件') or '').strip(),
            '类型': str(it.get('类型') or '').strip(),
            '用途': purpose,
            '状态': status,
            '格式': fmts,
            '格式关系': rel,
            '共享文件ID': str(it.get('共享文件ID') or '').strip(),
            '依据': basis,
        })

    missing_d13 = []
    if include_d13 and target_stage in ('可编辑设计', '打样', '正式生产'):
        missing_d13 = [s for s in skus if s not in d13_skus]

    # Count unique physical deliverable files (shared file IDs are not double-counted)
    unique_files = set()
    for idx, row in enumerate(normalized):
        if row['状态'] in ('必交', '条件触发'):
            unique_files.add(row['共享文件ID'] or f'item-{idx}')

    return {
        '目标阶段': target_stage,
        '款号清单': list(skus),
        '已确认': bool(confirmed),
        '清单项': normalized,
        '独立文件计数': len(unique_files),
        '缺失D13款号': missing_d13,
        '待解释格式项': ambiguous,
        '已选制作软件': [],  # Never pre-selected before user confirmation!
    }


def select_tools_after_checklist(checklist, available_tools):
    """15-1 strict gate: select tools ONLY after checklist confirmation, never silently dropping/changing formats."""
    require(isinstance(checklist, dict), '交付清单无效')
    require(checklist.get('已确认') is True, '15-1 须先由用户确认交付清单与格式，再选择制作工具')
    require(not checklist.get('缺失D13款号'), f'15-1 交付清单遗漏 D13 核心画稿款号：{checklist.get("缺失D13款号")}')
    require(not checklist.get('待解释格式项'), f'15-1 存在未解释的歧义格式项：{checklist.get("待解释格式项")}')

    avail = {str(t).strip() for t in (available_tools or [])}
    assignments = []
    gaps = []
    for row in checklist.get('清单项') or []:
        if row['状态'] not in ('必交', '条件触发'):
            continue
        fmts = row['格式']
        if not fmts:
            gaps.append({'款号': row['款号'], '用途': row['用途'], '缺口': '未锁定具体文件扩展名'})
            continue
        if row['格式关系'] == '任选':
            chosen_fmt = next((f for f in fmts if _tool_available(f, avail)), None)
            if chosen_fmt is None:
                gaps.append({'款号': row['款号'], '用途': row['用途'], '目标格式': fmts,
                             '缺口': f'本机缺少可生成 {"/".join(fmts)} 的工具，保留原要求，禁止擅自改格式或删项'})
            else:
                assignments.append({'款号': row['款号'], '用途': row['用途'], '格式': chosen_fmt, '工具': _pick_tool(chosen_fmt, avail)})
        else:
            # 单一 or 并交: every required format must be satisfied
            for f in fmts:
                if _tool_available(f, avail):
                    assignments.append({'款号': row['款号'], '用途': row['用途'], '格式': f, '工具': _pick_tool(f, avail)})
                else:
                    gaps.append({'款号': row['款号'], '用途': row['用途'], '目标格式': [f],
                                 '缺口': f'本机缺少可生成 {f} 的工具，保留原要求，禁止擅自降级格式或删除交付项'})

    return {
        '状态': '有能力缺口' if gaps else '已就绪',
        '保留原交付清单未删改': True,
        '工具分配': assignments,
        '能力缺口': gaps,
    }


def _tool_available(fmt, avail_set):
    candidates = TOOL_FOR_FORMAT.get(fmt, '').split('/')
    return any(c in avail_set for c in candidates if c)


def _pick_tool(fmt, avail_set):
    for c in TOOL_FOR_FORMAT.get(fmt, '').split('/'):
        if c in avail_set:
            return c
    return ''

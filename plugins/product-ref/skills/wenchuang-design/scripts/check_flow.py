"""Step 07 self-check, user inspection, reject/modify-or-redo inquiry, and workflow relocation.
Uses Python 3.11+ stdlib; optionally uses pypdf when installed for deep PDF preflight."""
from pathlib import Path
from xml.etree import ElementTree as ET
import datetime, json, os, re, zipfile
import route, scope, production, geometry

MM_PT = 72.0 / 25.4
SKIP_EXTS = {'.exe', '.cmd', '.bat', '.ps1', '.lnk', '.jsx', '.py', '.js', '.vbs', '.msi', '.tmp', '.download', '.key', '.pem', '.p12', '.pfx', '.env'}
SECRET_FILENAMES = {'token.json', 'credentials.json', 'secrets.json', 'secret.json', 'apikey.json', 'api_key.json', '.env'}
PROPRIETARY_EXTS = {'.cdr', '.ai', '.psd', '.psb', '.obj', '.fbx', '.blend', '.stl', '.pptx', '.docx'}
DELIVER_SUBDIRS = ('01_效果图', '02_设计源文件', '03_工程图', '04_工艺与刀线', '05_三维模型', '06_配件与材料', '07_包装', '08_审核资料')

STAGES = [
    {
        '编号': 'STEP-03',
        '名称': '需求参数梳理',
        '说明': '产品、尺寸、材质、工艺、预算、交期或交付格式等基础需求口径变更或有误。',
        '续跑入口': '更新项目需求文本并运行 design.py intake，再整理项目参数 JSON。',
        '下游阶段': ['STEP-04', 'STEP-05', 'STEP-06-GATE', 'T1-T7', 'STEP-07'],
        '关键词': ['需求', '参数', '预算', '尺寸', '数量', '品类', '交付格式', '口径'],
    },
    {
        '编号': 'STEP-04',
        '名称': '文化元素与创意方案',
        '说明': '文化依据、风格色板、禁用项、创意立意或备选方向需调整或更换。',
        '续跑入口': '更新项目 JSON 后运行 design.py build 与 design.py select 确认方向。',
        '下游阶段': ['STEP-05', 'STEP-06-GATE', 'T1-T7', 'STEP-07'],
        '关键词': ['文化', '元素', '风格', '色板', '方案', '立意', '禁用', '创意', '方向'],
    },
    {
        '编号': 'STEP-05',
        '名称': '设计资源库比对',
        '说明': '制作范围、规范条款或设计资源库比对结果需重新核对。',
        '续跑入口': '运行 design.py scope（如有扩展索引则加 --index）重生成制作清单。',
        '下游阶段': ['STEP-06-GATE', 'T1-T7', 'STEP-07'],
        '关键词': ['资源库', '比对', '制作清单', '规范条款', '范围'],
    },
    {
        '编号': 'STEP-06-GATE',
        '名称': '前置门禁与库外重索引（S1–S4）',
        '说明': '需处理未选方案（S1）、规范冲突选项（S2）、专业网站/原件待确认（S3）或库外重索引新编号（S4）。',
        '续跑入口': '按需运行 design.py reindex 分配新编号，补齐门禁决策后重跑 design.py route。',
        '下游阶段': ['T1-T7', 'STEP-07'],
        '关键词': ['门禁', '冲突', 'S1', 'S2', 'S3', 'S4', '索引', '编号', '未索引'],
    },
    {
        '编号': 'T1',
        '名称': '画面插画与主视觉创作（含 PS 抠图分层）',
        '说明': '画面构图、风格效果不满意需换方式重新出图，或 PS 抠图与分层需返工。',
        '续跑入口': '重走 T1：确认五类出图方式 → 拉取对应工具生图 → 在 PS 完成抠图与分层。',
        '下游阶段': ['T2', 'T3', 'T4', 'T7', 'STEP-07'],
        '关键词': ['插画', '主视觉', '出图', '生图', '抠图', '分层', 'PSD', 'PS', '画风', '构图'],
    },
    {
        '编号': 'T2',
        '名称': '常规 2D 平面印刷与排版',
        '说明': '出血、安全区、CMYK、单黑 K100、文字转曲、条码、版面或软件独立出稿存在问题。',
        '续跑入口': '重走 T2：按有无成品图由各软件独立操作出稿（CDR 20 版 / 工厂低版本 / PDF）。',
        '下游阶段': ['T7', 'STEP-07'],
        '关键词': ['印刷', '排版', '出血', 'CMYK', '单黑', '复合黑', '转曲', '条码', 'CDR', 'PDF', 'RGB', '透明'],
    },
    {
        '编号': 'T3',
        '名称': '特种工艺版与精密雕刻/模切刀线',
        '说明': '烫金/压凹工艺线宽、镂空/纸雕刀线、九宫格间隔、折页套准或无纺布分色有问题。',
        '续跑入口': '重走 T3：核对用户独立要求或按专业网站 + Wiki + 资源库返工，最终以真实可信专业网站（标网址）校验。',
        '下游阶段': ['T7', 'STEP-07'],
        '关键词': ['烫金', '活版', '压凹', '刀线', '雕刻', '镂空', '模切', '折页', '套准', '丝印', '工艺版', 'SVG'],
    },
    {
        '编号': 'T4',
        '名称': '多层级结构与立体配件工程图',
        '说明': '多层级拆解图、磁铁/五金/裁片标注、尺寸公差或零件明细表存在问题。',
        '续跑入口': '重走 T4：核对用户独立要求或按专业网站 + Wiki + 资源库返工，最终以真实可信专业网站（标网址）校验。',
        '下游阶段': ['T7', 'STEP-07'],
        '关键词': ['冰箱贴', '钥匙扣', '毛绒', '胸针', '拼图', '结构', '配件', '五金', '磁铁', '工程图', '分解图', '零件'],
    },
    {
        '编号': 'T5',
        '名称': '3D 建模与白模 / 三视图',
        '说明': '立体效果图、复杂度判定、白模/材质渲染/2D+3D 混合、OBJ/渲染图或复杂件三视图需返工。',
        '续跑入口': '重走 T5：出效果图（跳过 PS）→ 判定是否圆润/复杂 → 输出 OBJ 与渲染图，或输出三视图即止。',
        '下游阶段': ['T7', 'STEP-07'],
        '关键词': ['3D', '三维', '建模', '白模', 'OBJ', '渲染', 'Blender', '三视图', '圆润'],
    },
    {
        '编号': 'T6',
        '名称': '配套包装与附件制作',
        '说明': '悬浮盒、挂钩盒、卡头、背卡或外盒刀模与净空存在问题。',
        '续跑入口': '重走 T6：有工厂原版按原版修改/重做；无原版查真实可信专业网站（标网址）修正。',
        '下游阶段': ['T7', 'STEP-07'],
        '关键词': ['包装', '悬浮盒', '挂钩盒', '卡头', '背卡', '外盒', '刀版', '刀模', '净空'],
    },
    {
        '编号': 'T7',
        '名称': '合规附带件与交付整理（预检与打包）',
        '说明': '建筑实景对照图、源文件齐全性、交付区误入禁投参考稿或打包清单需修正。',
        '续跑入口': '重走 T7：补齐交付文件与实景对照图，清理禁投参考稿，重跑自检与安全打包。',
        '下游阶段': ['STEP-07'],
        '关键词': ['打包', '交付', 'ZIP', '对照图', '实景', '题字', '参考', '禁止投产', '缺件', '预检'],
    },
    {
        '编号': 'M1',
        '名称': '市场可行性与成本利润测算',
        '说明': '市场可行性分级报告缺失或结构无效、利润测算缺项或与 BOM 不一致需返工。',
        '续跑入口': '重走 M1：按数据来源三步走（行业 Wiki → 浏览器查平台 → 用户兜底填写）补齐证据后，运行 market_eval.py rank / profit 重新生成市场报告。',
        '下游阶段': ['STEP-07'],
        '关键词': ['市场', '可行性', '分级', '利润', '测算', 'SABCD', '成本', '毛利', '保本', 'BOM'],
    },
]
STAGE_MAP = {s['编号']: s for s in STAGES}
VALID_VERDICTS = ('通过', '不通过')
VALID_ACTIONS = ('修改', '重做')


def _is_junction(path):
    try:
        st = os.lstat(path)
        return bool(getattr(st, 'st_reparse_tag', 0))
    except OSError:
        return False


_SIZE_PAIR = re.compile(r'(\d+(?:\.\d+)?)\s*(?:mm)?\s*[×xX*]\s*(\d+(?:\.\d+)?)')


def _expected_pdf_size(params):
    size = params.get('尺寸', {}).get('值') if params.get('尺寸', {}).get('状态') not in ('有冲突', '不适用') else None
    bleed_raw = params.get('出血', {}).get('值', '') if params.get('出血', {}).get('状态') not in ('有冲突', '不适用') else ''
    bleed = scope.mm(bleed_raw)
    if isinstance(size, list) and len(size) >= 2 and all(isinstance(x, (int, float)) and x > 0 for x in size[:2]):
        return (float(size[0]), float(size[1]), float(bleed) if bleed is not None else 3.0)
    return None


def _expected_pdf_sizes(params):
    """Accept several legitimate trim sizes: the finished page plus any spread/part size
    declared in 分件尺寸 (e.g. a saddle-stitch cover spread wider than the page)."""
    main = _expected_pdf_size(params)
    sizes = [main] if main else []
    row = params.get('分件尺寸', {})
    text = row.get('值', '') if row.get('状态') not in ('有冲突', '不适用') else ''
    if isinstance(text, list):
        text = ' '.join(str(v) for v in text)
    if not isinstance(text, str):
        return sizes
    bleed = main[2] if main else 3.0
    for w, h in _SIZE_PAIR.findall(text):
        pair = (float(w), float(h), bleed)
        if not any(abs(pair[0] - s[0]) < 0.1 and abs(pair[1] - s[1]) < 0.1 for s in sizes):
            sizes.append(pair)
    return sizes


def _size_options(size):
    """Normalise one size tuple or a list of size tuples into a list of (w, h, bleed)."""
    if not size:
        return []
    if isinstance(size, (list, tuple)) and size and isinstance(size[0], (list, tuple)):
        return [tuple(s) for s in size]
    return [tuple(size)]


def _resolve_extgstate(resources, name):
    """Resolve a /gs operator's referenced ExtGState to its object, or None when unresolvable."""
    eg = resources.get('/ExtGState') if resources else None
    if eg is None:
        return None
    if hasattr(eg, 'get_object'):
        eg = eg.get_object()
    obj = eg.get(name) if hasattr(eg, 'get') else None
    if obj is None:
        return None
    if hasattr(obj, 'get_object'):
        obj = obj.get_object()
    return obj


def _gs_advanced(gs):
    """True only when a graphics state actually uses transparency, blend, soft mask or overprint.

    Illustrator emits a benign default `/gs /GS0` with `/BM /Normal`, `/CA 1`, `/ca 1`,
    `/SMask /None` and overprint off; that must not be reported as an advanced instruction.
    """
    if gs is None:
        return False

    def get(k, default=None):
        if not hasattr(gs, 'get'):
            return default
        v = gs.get(k, default)
        if hasattr(v, 'get_object'):
            v = v.get_object()
        return v

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    bm = str(get('/BM', '/Normal'))
    if bm not in ('/Normal', '/Compatible'):
        return True
    ca = num(get('/CA', 1))
    ca2 = num(get('/ca', 1))
    if (ca is not None and ca < 1) or (ca2 is not None and ca2 < 1):
        return True
    smask = get('/SMask')
    if smask is not None and str(smask) != '/None':
        return True
    # pypdf BooleanObject lacks __bool__, so compare via __eq__ instead of truthiness.
    if get('/OP') == True or get('/op') == True:
        return True
    return False


def inspect_pdf(path, size=None, page_sizes=None):
    """Inspect a PDF using pypdf (ported & hardened from Wenchuang toolbox checks.py).

    When `page_sizes` is provided (dict {1-based page_no: (w, h, bleed)} or list[(w, h, bleed), ...]),
    each page is checked strictly against its own expected size (04-3 / 19-1) so swapped cover/inner
    pages are caught with exact page numbers.
    """
    try:
        from pypdf import PdfReader
        from pypdf.generic import ContentStream
    except ImportError:
        return {'状态': '不通过', '详情': ['当前 Python 环境未安装 pypdf，跳过 PDF 内容流与尺寸框自动检查；请使用独立 venv 或原软件复核。'], '命中项': ['缺 pypdf']}

    r = PdfReader(str(path))
    if not len(r.pages):
        return {'状态': '不通过', '详情': ['PDF 没有页面'], '命中项': ['无页面']}

    def checkstream(obj, resources, notes, seen, depth=0):
        if depth > 10:
            notes.add('嵌套过深，未查完')
            return
        if obj is None:
            notes.add('无内容')
            return
        ops = ContentStream(obj, r).operations
        if not any(op in b'S s f f* F B B* b b* Do sh INLINE'.split() for _,op in ops):
            notes.add('无内容或没有绘制指令')
        for args, op in ops:
            if op in (b'rg', b'RG'):
                notes.add('RGB 矢量色')
            if op in (b'g', b'G'):
                notes.add('灰度色需复核')
            if op in (b'k', b'K') and len(args) >= 4 and float(args[3]) >= 0.99 and any(float(i) > 0 for i in args[:3]):
                notes.add('K 接近 100% 且含 CMY，检查复合黑')
            if op in (b'TJ', b'Tj', b"'", b'"'):
                notes.add('含文字，检查转曲')
            if op in (b'cs', b'CS') and args and str(args[0]) != '/DeviceCMYK':
                notes.add('专色或其他色彩空间需人工核实')
            if op in (b'sh', b'INLINE IMAGE', b'scn', b'SCN'):
                notes.add('渐变、透明或高级色彩指令需复核')
            if op == b'gs' and args:
                gs = _resolve_extgstate(resources, args[0])
                if gs is None or _gs_advanced(gs):
                    notes.add('渐变、透明或高级色彩指令需复核')
            if op == b'Do' and args and '/XObject' in resources:
                xo = resources['/XObject'][args[0]]
                if hasattr(xo, 'get_object'):
                    xo = xo.get_object()
                if id(xo) in seen:
                    continue
                seen.add(id(xo))
                if xo.get('/Subtype') == '/Image':
                    if str(xo.get('/ColorSpace')) != '/DeviceCMYK':
                        notes.add('位图色彩空间非直接 CMYK')
                    if '/SMask' in xo:
                        notes.add('位图带透明蒙版')
                elif xo.get('/Subtype') == '/Form':
                    sub_res = xo.get('/Resources', resources)
                    if hasattr(sub_res, 'get_object'):
                        sub_res = sub_res.get_object()
                    checkstream(xo, sub_res, notes, seen, depth + 1)
                else:
                    notes.add('未知外部对象需复核')

    blocking_keywords = ('缺显式成品框','无内容','嵌套过深','RGB 矢量色', '复合黑', '含文字，检查转曲', '位图色彩空间非直接 CMYK', '成品尺寸不符', '出血不足', '出血框超出页面')
    details = []
    all_notes = set()
    hard_fail = False
    for i, p in enumerate(r.pages, 1):
        notes = set()
        if '/TrimBox' not in p or '/BleedBox' not in p:
            notes.add('缺显式成品框或出血框')
        t, bl, m = p.trimbox, p.bleedbox, p.mediabox
        scale = float(p.get('/UserUnit', 1)) / MM_PT
        w, h = float(t.width) * scale, float(t.height) * scale
        margins = [(float(t[j]) - float(bl[j])) * scale * (1 if j < 2 else -1) for j in range(4)]
        if any((float(bl[j]) - float(m[j])) * (1 if j < 2 else -1) < -0.02 for j in range(4)):
            notes.add('出血框超出页面')
        options = _size_options(size)
        page_expected = None
        if isinstance(page_sizes, dict) and i in page_sizes:
            page_expected = page_sizes[i]
        elif isinstance(page_sizes, list) and i - 1 < len(page_sizes):
            page_expected = page_sizes[i - 1]
        if page_expected is not None:
            ew, eh, eb = page_expected
            if abs(w - ew) > 0.1 or abs(h - eh) > 0.1:
                notes.add(f'第{i}页成品尺寸不符（实测 {w:.2f} × {h:.2f} mm，期望 {ew:g} × {eh:g} mm，请核对页序与文件对应关系）')
            B = eb
        elif options:
            matched = next((o for o in options if abs(w - o[0]) <= 0.1 and abs(h - o[1]) <= 0.1), None)
            if matched is None:
                accepted = ' 或 '.join(f'{o[0]:g} × {o[1]:g}' for o in options)
                notes.add(f'成品尺寸不符（实测 {w:.2f} × {h:.2f} mm，可接受 {accepted} mm）')
            B = matched[2] if matched else options[0][2]
        else:
            B = 3.0
        if min(margins) < B - 0.03:
            notes.add(f'出血不足 {B:g} mm')
        if p.rotation:
            notes.add('存在页面旋转，请核对方向')
        res = p.get('/Resources', {})
        if hasattr(res, 'get_object'):
            res = res.get_object()
        checkstream(p.get_contents(), res, notes, set())
        all_notes |= notes
        if any(any(bk in n for bk in blocking_keywords) for n in notes):
            hard_fail = True
        details.append(
            f'第{i}页 {w:.2f} × {h:.2f} mm，四边出血（左下右上）' + ', '.join(f'{v:.2f}' for v in margins) + ' mm：' + ('、'.join(sorted(notes)) or '抽查项未见异常')
        )
    status = '不通过' if hard_fail else ('提醒' if all_notes else '通过')
    return {'状态': status, '详情': details, '命中项': sorted(all_notes)}


def inspect_svg(path):
    """Inspect an SVG for cut lines, foil/screen stroke widths, unoutlined text, and reference markers."""
    root = ET.parse(path).getroot()
    notes = set()
    try:
        _,_,cuts,_,findings=geometry.svg_data(root)
        count=len(cuts)
        notes.update(findings)
    except Exception as exc:
        count=0
        notes.add('几何无法验证 '+str(exc))
    for e in root.iter():
        if e.tag.split('}')[-1]=='text':
            notes.add('有文字，请检查转曲')
        if e.tag.split('}')[-1]=='image':
            notes.add('含嵌入位图，非纯矢量')
        if e.get('id')=='NOTE':
            notes.add('含参考标记，禁止投产')
        if any(k.lower().startswith('on') for k in e.attrib):
            notes.add('含动态事件，禁止交付')
    hard_fail=bool(notes-{'有未分组描边，请明确工艺层'})
    if not count:
        notes.add('未识别 CUT 或刀线组')
    status = '不通过' if hard_fail else ('提醒' if notes else '通过')
    detail = f'识别 {count} 个刀线检查线段。' + ('、'.join(sorted(notes)) or '基础检查未见异常') + '。SVG 仅作路径交换，需在印刷软件确认颜色。'
    return {'状态': status, '详情': [detail], '命中项': sorted(notes)}


def _is_reference_artifact(filepath):
    name = filepath.name
    if '参考' in name or '禁止投产' in name:
        return True, '文件名含参考或禁止投产标记'
    ext = filepath.suffix.lower()
    if ext == '.svg':
        try:
            txt = filepath.read_text('utf8', errors='ignore')
            if ET.fromstring(txt).find('.//*[@id="NOTE"]') is not None and '禁止投产' in txt:
                return True, 'SVG 含工具箱参考禁投标识（id="NOTE"）'
        except Exception:
            pass
    if ext == '.pdf':
        try:
            with filepath.open('rb') as src:
                if src.read(5)!=b'%PDF-':return False,''
            from pypdf import PdfReader
            title = str((PdfReader(str(filepath)).metadata or {}).get('/Title', ''))
            if title.startswith('仅供参考 · '):
                return True, 'PDF 元数据标示仅供参考，禁止投产'
        except Exception:
            pass
    return False, ''


def _png_info(path):
    """Read PNG width/height/DPI from IHDR and pHYs chunks (stdlib only)."""
    with open(path, 'rb') as f:
        if f.read(8) != b'\x89PNG\r\n\x1a\n':
            raise ValueError('非 PNG 文件')
        width = height = dpi = None
        while True:
            head = f.read(8)
            if len(head) < 8:
                break
            length = int.from_bytes(head[:4], 'big')
            ctype = head[4:8]
            data = f.read(length)
            f.read(4)
            if ctype == b'IHDR':
                width = int.from_bytes(data[0:4], 'big')
                height = int.from_bytes(data[4:8], 'big')
            elif ctype == b'pHYs' and len(data) >= 9:
                ppu = int.from_bytes(data[0:4], 'big')
                if data[8] == 1 and ppu:
                    dpi = round(ppu * 0.0254)
            elif ctype in (b'IDAT', b'IEND'):
                break
    return width, height, dpi


PNG_VECTOR_HINT = re.compile(r'三视图|剖面图|刀版展示')
PNG_PREVIEW_HINT = re.compile(r'预览|效果图|效果预览|成品预览')


def _png_quality(f):
    """Image quality gate.

    Engineering drawings (三视图/剖面图/刀版展示图) must ship as SVG/AI vectors;
    preview/effect renders must be >=2000px on the long edge and >=300DPI.
    """
    rel = f.name
    try:
        width, height, dpi = _png_info(f)
    except Exception as exc:
        return {'report': {'状态': '不通过', '详情': [f'PNG 读取失败：{exc}'], '命中项': []},
                'blocking': [{'项目': f'PNG 无法读取 · {rel}', '说明': str(exc), '关联阶段': 'T7'}],
                'warnings': []}
    long_edge = max(width or 0, height or 0)
    detail = f'{width}x{height}px，DPI={dpi if dpi else "未标注"}'
    if PNG_VECTOR_HINT.search(f.stem):
        return {'report': {'状态': '不通过',
                           '详情': [detail + '；三视图/剖面图/刀版展示图须交付 SVG/AI 矢量文件，不接受 PNG'],
                           '命中项': ['工程图须矢量']},
                'blocking': [{'项目': f'工程图须矢量版 · {rel}',
                               '说明': f'「{f.stem}」属三视图/剖面图/刀版展示类，须提供 SVG/AI 矢量文件（当前 PNG：{detail}）。',
                               '关联阶段': 'T7'}],
                'warnings': []}
    if PNG_PREVIEW_HINT.search(f.stem):
        issues = []
        if long_edge < 2000:
            issues.append(f'长边 {long_edge}px < 2000px')
        if dpi is not None and dpi < 300:
            issues.append(f'DPI {dpi} < 300')
        if issues:
            return {'report': {'状态': '不通过',
                               '详情': [detail + '；' + '；'.join(issues) + '（须长边 ≥2000px 且 ≥300DPI）'],
                               '命中项': ['低清预览图']},
                    'blocking': [{'项目': f'预览图清晰度不足 · {rel}',
                                   '说明': f'「{f.stem}」须长边 ≥2000px 且 ≥300DPI：' + '；'.join(issues) + '。',
                                   '关联阶段': 'T7'}],
                    'warnings': []}
        warnings = []
        if dpi is None:
            warnings.append({'项目': f'预览图缺 DPI 标注 · {rel}', '说明': f'{detail}；建议导出时写入 300DPI。'})
        return {'report': {'状态': '通过', '详情': [detail], '命中项': []}, 'blocking': [], 'warnings': warnings}
    return {'report': {'状态': '提醒', '详情': [detail], '命中项': []},
            'blocking': [],
            'warnings': [{'项目': f'图片需人工复核 · {rel}', '说明': f'{detail}；已收录交付清单。'}]}


def _check_market_report(f):
    """Validate 市场可行性分级报告.json / 利润测算_*.json structure (M1 selfcheck)."""
    try:
        data = json.loads(f.read_text('utf-8-sig'))
    except Exception as exc:
        return '不通过', f'JSON 解析失败：{exc}', ['市场报告无法解析']
    if not isinstance(data, dict):
        return '不通过', '市场报告不是 JSON 对象', ['市场报告结构无效']
    if '市场可行性' in f.stem:
        ranked = data.get('ranked')
        if ranked is None:
            ranked = data.get('ranked_items')
        missing = [k for k in ('project', 'tier_summary') if k not in data]
        if ranked is None:
            missing.append('ranked / ranked_items')
        if missing:
            return '不通过', '分级报告缺少字段：' + '、'.join(missing), ['分级报告缺字段']
        if not isinstance(data['tier_summary'], dict) or not isinstance(ranked, list):
            return '不通过', 'tier_summary 或排序项类型错误', ['分级报告结构无效']
        bad = [str(it.get('name', '?')) for it in ranked
               if not isinstance(it, dict) or 'tier' not in it or 'total' not in it]
        if bad:
            return '不通过', '排序项缺 tier/total：' + '、'.join(bad), ['分级报告缺分级字段']
        ts = data['tier_summary']
        return '通过', f"已排名 {len(ranked)} 款（S{ts.get('S', 0)}/A{ts.get('A', 0)}/B{ts.get('B', 0)}/C{ts.get('C', 0)}/D{ts.get('D', 0)}）", []
    if '利润测算' in f.stem:
        missing = [k for k in ('inputs', 'metrics', 'verdict') if k not in data]
        if missing:
            return '不通过', '利润测算缺少字段：' + '、'.join(missing), ['利润测算缺字段']
        m = data.get('metrics', {})
        if not isinstance(m, dict) or 'net_margin_pct' not in m:
            return '不通过', '利润测算缺少 net_margin_pct 指标', ['利润测算缺指标']
        return '通过', f"净利率 {m.get('net_margin_pct')}%，保本量 {m.get('breakeven_units')}", []
    return '提醒', '市场相关 JSON 已收录', []


def scan_deliverables(deliver_dir, expected_size=None, expected_formats='',profile=None):
    """Scan a deliverable directory safely (ported from Wenchuang toolbox studio.py + checks.py)."""
    base = Path(deliver_dir)
    if route._inside(base, scope.LIB):
        raise ValueError('禁止将设计资源库目录作为交付区检查或打包')
    if (base / '交付区').is_dir():
        base = base / '交付区'
    if base.is_symlink() or _is_junction(base) or not base.is_dir():
        raise ValueError(f'无效的交付目录：{deliver_dir}')

    base=base.resolve()
    resolved_base = base
    deliverable_files = []
    skipped = []
    file_reports = []
    blocking_issues = []
    warnings = []

    for cur_root, folders, names in os.walk(base):
        for entry_name in folders + names:
            entry = Path(cur_root) / entry_name
            if entry.is_symlink() or _is_junction(entry) or not entry.resolve().is_relative_to(resolved_base):
                raise ValueError(f'交付区禁止使用符号链接、联结点或越界路径：{entry}')
        for q in sorted(names):
            if q.lower() in SECRET_FILENAMES or any(k in q.lower() for k in ('secret', 'credential', 'apikey', 'api_key')):
                f_sec = Path(cur_root) / q
                rel_sec = f_sec.relative_to(base).as_posix()
                skipped.append({'路径': rel_sec, '原因': '敏感凭据/密钥文件，严禁进入正式交付包'})
                warnings.append({'项目': '跳过敏感凭据文件', '说明': f'{rel_sec} 已自动排除出正式交付包。'})
                continue
            if q.startswith(('~$', '.')) or q.lower() in ('thumbs.db', 'desktop.ini'):
                continue
            f = Path(cur_root) / q
            rel = f.relative_to(base).as_posix()
            ext = f.suffix.lower()
            is_ref, ref_why = _is_reference_artifact(f)
            if is_ref:
                skipped.append({'路径': rel, '原因': ref_why})
                blocking_issues.append({'项目': '交付区混入禁投参考稿', '说明': f'{rel}（{ref_why}），打包时将排除，请清理或替换为正式文件。', '关联阶段': 'T7'})
                continue
            if ext in SKIP_EXTS:
                skipped.append({'路径': rel, '原因': f'禁用或临时文件扩展名 {ext}'})
                warnings.append({'项目': '跳过非交付文件', '说明': f'{rel}（{ext}），打包时自动排除。'})
                continue
            try:
                production.format_check(f)
                if ext=='.pdf':
                    size=expected_size
                    if profile and profile['卡片mm'] and re.search('卡|NFC',f.stem,re.I):
                        opts=_size_options(expected_size)
                        size=(*profile['卡片mm'],opts[0][2] if opts else 3)
                    res=inspect_pdf(f,size)
                if ext=='.svg':
                    res=inspect_svg(f)
            except Exception as exc:
                blocking_issues.append({'项目':'文件内容或格式无效 · '+rel,'说明':str(exc),'关联阶段':'T3' if ext in ('.dxf','.svg') else 'T1' if ext in ('.psd','.psb') else 'T2'})
                skipped.append({'路径':rel,'原因':str(exc)})
                continue
            deliverable_files.append(f)
            if ext == '.pdf':
                file_reports.append({'路径': rel, '类型': 'PDF', **res})
                if res['状态'] == '不通过':
                    blocking_issues.append({'项目': f'PDF 预检不通过 · {rel}', '说明': '；'.join(res['详情']), '关联阶段': 'T2'})
                elif res['状态'] == '提醒':
                    warnings.append({'项目': f'PDF 需人工复核 · {rel}', '说明': '；'.join(res['详情'])})
            elif ext == '.svg':
                file_reports.append({'路径': rel, '类型': 'SVG', **res})
                if res['状态'] == '不通过':
                    blocking_issues.append({'项目': f'SVG 预检不通过 · {rel}', '说明': '；'.join(res['详情']), '关联阶段': 'T3'})
                elif res['状态'] == '提醒':
                    warnings.append({'项目': f'SVG 需人工复核 · {rel}', '说明': '；'.join(res['详情'])})
            elif ext == '.png':
                _png = _png_quality(f)
                file_reports.append({'路径': rel, '类型': 'PNG', **_png['report']})
                blocking_issues.extend(_png['blocking'])
                warnings.extend(_png['warnings'])
            elif ext == '.json' and ('市场可行性' in f.stem or '利润测算' in f.stem):
                mstatus, mdetail, mhits = _check_market_report(f)
                file_reports.append({'路径': rel, '类型': 'JSON', '状态': mstatus, '详情': [mdetail], '命中项': mhits})
                if mstatus == '不通过':
                    blocking_issues.append({'项目': f'市场报告无效 · {rel}', '说明': mdetail, '关联阶段': 'M1'})
                elif mstatus == '提醒':
                    warnings.append({'项目': f'市场报告需复核 · {rel}', '说明': mdetail})
            elif ext in PROPRIETARY_EXTS:
                file_reports.append({'路径': rel, '类型': ext.lstrip('.').upper(), '状态': '提醒', '详情': ['专有格式已纳入清单，内部图层/颜色/网格需原软件人工复核。'], '命中项': []})
                warnings.append({'项目': f'专有格式需原软件复核 · {rel}', '说明': '当前自动预检仅校验存在性，须在对应软件内核实分层与参数。'})
            else:
                file_reports.append({'路径': rel, '类型': ext.lstrip('.').upper() or 'FILE', '状态': '通过', '详情': ['已收录至交付清单。'], '命中项': []})

    if not deliverable_files:
        blocking_issues.append({'项目': '交付目录为空', '说明': '交付区内没有可交付的正式文件。', '关联阶段': 'T7'})

    # Check declared deliverable formats against actual file extensions
    found={production.ALIASES.get(f.suffix[1:].upper(),f.suffix[1:].upper()) for f in deliverable_files}
    for group in production.requirements(expected_formats):
        if not found & group:
            label=' 或 '.join(sorted(group))
            stage='T3' if group & {'SVG','DXF'} else 'T1' if 'PSD' in group else 'T5' if group & {'OBJ','BLEND','FBX','STL'} else 'T2'
            blocking_issues.append({'项目':'缺少指定交付格式 '+label,'说明':'未检出有效的 '+label+' 文件。','关联阶段':stage})
    return {
        '交付根目录': str(base),
        '文件SHA256':{f.relative_to(base).as_posix():production.sha(f) for f in deliverable_files},
        '正式文件数': len(deliverable_files),
        '正式文件列表': [f.relative_to(base).as_posix() for f in deliverable_files],
        '已跳过文件': skipped,
        '文件预检明细': file_reports,
        '阻断项': blocking_issues,
        '提醒项': warnings,
    }


def approved_scan(rep, base=None):
    info=(rep or {}).get('交付文件预检')
    if not info or not info.get('文件SHA256') or not rep.get('项目摘要'):
        raise ValueError('仅规划或旧版记录不能放行，请对实际交付文件重新自检')
    if rep.get('自检结论') not in ('通过','带提醒通过') or rep.get('阻断项') or info.get('阻断项'):
        raise ValueError('自检未通过，禁止打包和发布')
    if rep.get('核验摘要')!=report_digest(rep):
        raise ValueError('自检记录已更改，请重新核验')
    current=scan_deliverables(base or info['交付根目录'],expected_size=rep.get('尺寸校验'),expected_formats=rep['交付要求']['指定格式'],profile=rep['交付要求'])
    if current['阻断项'] or current['文件SHA256']!=info['文件SHA256']:
        raise ValueError('交付内容变更或复检失败，请重新自检并确认')
    return current


def checked_zip(base,target,manifest):
    import hashlib
    with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for rel in manifest:
            z.write(base/rel,rel)
    try:
        with zipfile.ZipFile(target) as z:
            for rel,h in manifest.items():
                with z.open(rel) as stream:
                    if hashlib.file_digest(stream,'sha256').hexdigest()!=h:
                        raise ValueError('打包时文件发生变化，请重新自检')
    except Exception:
        target.unlink()
        raise


def pack_deliverables(deliver_dir, out_dir, report=None):
    """Safely package deliverable files into a local ZIP (excluding reference/temp/script files)."""
    base = Path(deliver_dir)
    if (base / '交付区').is_dir():
        base = base / '交付区'
    out = Path(out_dir)
    if route._inside(out, scope.LIB) or route._inside(base, scope.LIB):
        raise ValueError('禁止对设计资源库目录执行打包或写入')
    scan = approved_scan(report,base)
    base=Path(scan['交付根目录'])
    if route._inside(out,base):
        raise ValueError('打包输出须在交付区外')
    files = [base / rel for rel in scan['正式文件列表']]
    if not files:
        raise ValueError('交付区内没有可打包的正式文件，请先补齐文件。')
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    zip_path = out / f'待复核_{stamp}.zip'
    checked_zip(base,zip_path,scan['文件SHA256'])
    return {'压缩包路径': str(zip_path), '收录文件数': len(files), '收录清单': scan['正式文件列表'], '已排除项': scan['已跳过文件']}


def _validate_evidence_urls(tasks, context):
    """Validate professional website URL citations required by T3/T4/T6."""
    ctx = context or {}
    sources = ctx.get('专业网站来源', [])
    issues = []
    warnings = []
    valid_by_mod = {}
    if isinstance(sources, list):
        for item in sources:
            if not isinstance(item, dict):
                continue
            mod = str(item.get('模块', '')).strip().upper()
            url = str(item.get('网址', '')).strip()
            if not route.is_valid_url(url):
                issues.append({'项目': f'专业网站网址无效（{mod or "未标模块"}）', '说明': f'网址「{url or "空"}」不是合法的 http/https 地址，校验依据必须真实可信并附完整网址。', '关联阶段': mod if mod in STAGE_MAP else 'T3'})
            else:
                valid_by_mod.setdefault(mod, []).append(url)
    for t in tasks:
        tid = t['编号']
        if tid in ('T3', 'T4') and not valid_by_mod.get(tid):
            warnings.append({'项目': f'{tid} 缺少专业网站校验网址记录', '说明': f'{tid} 最终校验要求以真实可信的专业网站为主并标注网址，请确认已在执行上下文中附 URL。'})
        if tid == 'T6' and t.get('有无原版') is False and not valid_by_mod.get('T6'):
            warnings.append({'项目': 'T6 无原版时缺少专业网站网址记录', '说明': 'T6 在缺少工厂原版时须从专业网站查证并标注真实网址。'})
    return issues, warnings, valid_by_mod


def self_check(d, chosen=None, custom_index=None, context=None, deliver_dir=None, db=None, round_no=1, proof=None):
    """Run Step 07 automated self-check and generate user inspection checklist."""
    routed = route.plan_route(d, chosen=chosen, custom_index=custom_index, context=context, db=db)
    tasks = routed['制作任务单']
    blocking = []
    warnings = []

    # 1. Gate & planning consistency
    if routed['放行状态'] != '直接放行':
        for g in routed['门禁详情']:
            if g['阻塞']:
                stage_hint = 'STEP-04' if g['编号'] == 'S1' else 'STEP-06-GATE'
                blocking.append({'项目': f"前置门禁未通过 · {g['编号']}（{g['名称']}）", '说明': g['说明'], '关联阶段': stage_hint})

    # 2. Professional website URL audit for T3/T4/T6
    url_issues, url_warns, valid_urls = _validate_evidence_urls(tasks, context)
    blocking.extend(url_issues)
    warnings.extend(url_warns)

    # 3. Deliverable files preflight (toolbox integration)
    deliver_report = None
    exp_size=None
    if deliver_dir is not None:
        exp_size = _expected_pdf_sizes(d.get('参数', {}))
        exp_fmt = routed['交付要求']['指定格式']
        deliver_report = scan_deliverables(deliver_dir, expected_size=exp_size, expected_formats=exp_fmt,profile=routed['交付要求'])
        eng_extra = production.audit(routed['交付要求'],deliver_report,proof,tasks=tasks)
        blocking.extend(deliver_report['阻断项'])
        warnings.extend(deliver_report['提醒项'])
        if isinstance(eng_extra, dict):
            warnings.extend(eng_extra.get('提醒项') or [])
    else:
        warnings.append({'项目': '未指定交付目录', '说明': '本次仅完成规划、门禁与网址依据自检，未对实际 PDF/SVG/工程文件执行预检。'})

    if deliver_report is not None and (not routed['选定编号'] or d.get('选定编号') and routed['选定编号']!=d.get('选定编号')):
        blocking.append({'项目':'交付方案未锁定或不一致','说明':'请先选定正确方向，再自检。','关联阶段':'STEP-04'})
    if blocking:
        status = '不通过'
    elif warnings:
        status = '带提醒通过'
    else:
        status = '通过'

    # Build user inspection checklist
    checklist = [
        {'检查项': '方案与参数核对', '说明': f"确认产品「{routed['产品']}」、选定方案「{routed['选定编号'] or '未选定'}」与各项规格符合预期。"},
        {'检查项': '视觉与工程效果核对', '说明': '逐项检查当前已产出的效果图/三视图/分层源文件/印刷稿/工程图与包装结构是否满意。'},
        {'检查项': '自检阻断与提醒复核', '说明': f'本次自检结论为「{status}」（阻断项 {len(blocking)} 项，提醒项 {len(warnings)} 项），请确认是否接受或要求返工。'},
    ]
    if routed['交付要求']['生图任务']:
        checklist.extend([
            {'检查项':'原图回拼','说明':'按款逐项叠对轮廓、色彩、纹样、文字、零件数量及方向，确认没有自行增删。'},
            {'检查项':'实物可行性','说明':'按 1:1 核实材料厚度、孔槽、固定件、活动行程、间隙、闭合及打样。'},
            {'检查项':'印前核准','说明':'检查所有 SKU、刀版和印刷文件同版，逐色挖空叠印、转曲、出血和实尺校准。'}])
    if any(t['编号'] in ('T3', 'T4', 'T6') for t in tasks):
        checklist.append({'检查项': '专业网站校验依据核对', '说明': '核实 T3/T4/T6 引用的专业网站来源与网址真实可信。'})

    result = {
        '版本': '0.8',
        '检查轮次': round_no,
        '项目': routed['项目'],
        '项目摘要':production.digest(d),
        '尺寸校验':exp_size,
        '交付要求':routed['交付要求'],
        '产品': routed['产品'],
        '选定编号': routed['选定编号'],
        '自检结论': status,
        '阻断项': blocking,
        '提醒项': warnings,
        '专业网站校验网址': valid_urls,
        '交付文件预检': deliver_report,
        '关联路由': {
            '放行状态': routed['放行状态'],
            '命中门禁': routed['命中门禁'],
            '任务列表': [{'编号': t['编号'], '名称': t['名称'], '状态': t['状态']} for t in tasks],
        },
        '用户检查清单': checklist,
        '用户检查入口': {
            '待用户确认结果': list(VALID_VERDICTS),
            '若不通过须询问': {
                '处理方式选项': list(VALID_ACTIONS),
                '可重新定位流程位置': [{'编号': s['编号'], '名称': s['名称']} for s in STAGES],
            },
        },
        '边界说明': [
            '自动自检可核对门禁一致性、专业网站网址格式、PDF 成品框/出血/常见色彩与文字指令、SVG 刀线/工艺描边及禁投参考稿；D13 画稿逐款定位并校验有效图像内容、目标尺寸像素需求与纹样对照证据；OBJ 按索引规则校验面引用、退化面、闭合、自交与壁厚（工程核验开启时）。',
            'CDR/AI/PSD 专有文件内部图层、专色、视觉观感与实物装配公差仍须原软件及用户人工复核；模型自交/壁厚在大网格与实物试模仍须专用工具与工厂回签。',
        ],
    }


    result['核验摘要']=report_digest(result)
    return result


def report_digest(rep):
    return production.digest({k:v for k,v in rep.items() if k not in ('历史记录','核验摘要')})


def suggest_stages(check_report, reason=''):
    """Recommend candidate relocation stages based on user rejection reason and self-check issues."""
    scores = {}

    def bump(stage_id, pts, why):
        if stage_id not in STAGE_MAP:
            return
        cur = scores.setdefault(stage_id, {'编号': stage_id, '名称': STAGE_MAP[stage_id]['名称'], '权重': 0, '依据': []})
        cur['权重'] += pts
        if why not in cur['依据']:
            cur['依据'].append(why)

    text = str(reason or '')
    if text:
        for s in STAGES:
            for kw in s['关键词']:
                if kw.casefold() in text.casefold():
                    bump(s['编号'], 3, f'不通过原因命中「{kw}」')
    for b in check_report.get('阻断项', []):
        st = b.get('关联阶段')
        if st in STAGE_MAP:
            bump(st, 2, f"自检阻断：{b.get('项目')}")
    if not scores:
        # Fallback to first active production task or STEP-04
        for t in check_report.get('关联路由', {}).get('任务列表', []):
            if t['编号'] in STAGE_MAP:
                bump(t['编号'], 1, '当前项目命中的制作阶段')
                break
        if not scores:
            bump('STEP-04', 1, '默认回退至方案确认阶段')

    ranked = sorted(scores.values(), key=lambda x: (-x['权重'], list(STAGE_MAP).index(x['编号'])))
    return [{'编号': x['编号'], '名称': x['名称'], '推荐依据': '；'.join(x['依据'])} for x in ranked[:4]]


def handle_user_check(check_report, verdict, action=None, target_stage=None, reason='', pack=False, out_dir=None, history=None):
    """Process user inspection result:
    - 通过: finish & optionally package deliverables safely.
    - 不通过 (missing action or target_stage): ask user to choose 修改/重做 and confirm relocation stage.
    - 不通过 (with action & target_stage): relocate workflow to target_stage and output resume plan."""
    if verdict not in VALID_VERDICTS:
        raise ValueError(f'不支持的用户检查结论：{verdict}，可选：{" / ".join(VALID_VERDICTS)}')

    round_no = int(check_report.get('检查轮次', 1))
    prev_history = list(history or check_report.get('历史记录', []))
    record_base = {
        '版本': '0.8',
        '检查轮次': round_no,
        '项目': check_report.get('项目', '文创项目'),
        '产品': check_report.get('产品', ''),
        '选定编号': check_report.get('选定编号'),
        '自检结论': check_report.get('自检结论'),
        '用户检查结论': verdict,
        '用户意见': str(reason or '').strip(),
    }

    if verdict == '通过':
        approved_scan(check_report)
        record_base['自检摘要']=production.digest(check_report)
        pack_result = None
        deliver_info = check_report.get('交付文件预检')
        if pack:
            if not deliver_info or not deliver_info.get('交付根目录'):
                raise ValueError('启用 --pack 打包时，自检报告须包含有效的交付目录')
            if out_dir is None:
                raise ValueError('启用 --pack 打包时须提供输出目录')
            pack_result = pack_deliverables(deliver_info['交付根目录'], out_dir,check_report)
        entry = {'轮次': round_no, '结论': '通过', '意见': record_base['用户意见'], '动作': '打包交付' if pack_result else '通过放行'}
        return {
            **record_base,
            '流程状态': '用户检查通过，流程完成',
            '需要继续询问': False,
            '后续动作': '已通过用户检查，可进行最终交付与归档。' + ('（已生成本地待复核交付包）' if pack_result else '（如需本地打包，可加 --pack 生成待复核 ZIP）'),
            '打包结果': pack_result,
            '历史记录': prev_history + [entry],
        }

    # verdict == '不通过'
    recommended = suggest_stages(check_report, reason)
    if action is not None and action not in VALID_ACTIONS:
        raise ValueError(f'不支持的处理方式：{action}，仅支持：修改 / 重做')
    if target_stage is not None and target_stage not in STAGE_MAP:
        raise ValueError(f'未知的流程定位节点：{target_stage}，可选：{"、".join(STAGE_MAP)}')

    if not action or not target_stage:
        return {
            **record_base,
            '流程状态': '用户检查不通过，待询问修改或重做并确认流程定位',
            '需要继续询问': True,
            '待用户决策': {
                '问题1_处理方式': {
                    '问题': '本次检查不通过，您希望「修改」还是「重做」？',
                    '选项': [
                        {'值': '修改', '说明': '保留未受影响的既有成果与参数，仅在重新定位的环节局部修改并重跑下游验证。'},
                        {'值': '重做', '说明': '旧版归档保留不覆盖，新建下一版本号目录，从重新定位的环节推倒重来。'},
                    ],
                    '当前已选': action,
                },
                '问题2_重新定位流程位置': {
                    '问题': '请确认要重新定位到哪一个流程位置再继续执行？',
                    '推荐定位': recommended,
                    '全部可选位置': [{'编号': s['编号'], '名称': s['名称'], '说明': s['说明']} for s in STAGES],
                    '当前已选': target_stage,
                },
            },
            '历史记录': prev_history,
        }

    # Both action (修改/重做) and target_stage are confirmed by the user -> relocate!
    stage = STAGE_MAP[target_stage]
    next_round = round_no + 1
    if action == '修改':
        mode_rule = '保留目标位置之前已确认的资产与未受影响分支，仅对定位点按用户意见做局部修改，并重跑受影响下游及下一轮自检/用户检查。'
        version_rule = f'沿用当前项目主线，修改产物另存新版本号（第 {next_round} 轮复核），不覆盖旧版原件。'
    else:
        mode_rule = '将本轮既有输出作为历史归档保留（不覆盖），新建下一版本号目录，从目标流程位置重新执行完整步骤及下游校验。'
        version_rule = f'新建独立版本目录（例如 _v{next_round:02d}）从 {target_stage} 重新起步，再进入第 {next_round} 轮自检与用户检查。'

    resume_steps = [
        f"1. 流程重新定位至【{stage['编号']} · {stage['名称']}】，执行模式：【{action}】。",
        f"2. 处理策略：{mode_rule}",
        f"3. 版本策略：{version_rule}",
        f"4. 本节点续跑入口：{stage['续跑入口']}",
        f"5. 完成后依次衔接下游：{' → '.join(stage['下游阶段'])}，并在第 {next_round} 轮重新运行 design.py selfcheck 与用户检查。",
    ]
    if record_base['用户意见']:
        resume_steps.insert(1, f"1a. 本轮用户不通过意见（须重点解决）：{record_base['用户意见']}")

    entry = {
        '轮次': round_no,
        '结论': '不通过',
        '意见': record_base['用户意见'],
        '处理方式': action,
        '重新定位': target_stage,
    }
    return {
        **record_base,
        '流程状态': f'已按用户选择「{action}」重新定位至 {target_stage}，继续流程',
        '需要继续询问': False,
        '处理方式': action,
        '重新定位': {
            '目标节点': stage['编号'],
            '节点名称': stage['名称'],
            '节点说明': stage['说明'],
            '续跑入口': stage['续跑入口'],
            '受影响下游': stage['下游阶段'],
            '下一检查轮次': next_round,
        },
        '续跑步骤': resume_steps,
        '历史记录': prev_history + [entry],
    }


def render_selfcheck_markdown(rep):
    def safe(x):
        return str(x).replace('|', '｜').replace('\n', ' ')

    lines = [
        f"# {safe(rep['项目'])} · 第 {rep['检查轮次']} 轮自检与用户检查单",
        '',
        f"- **产品**：{safe(rep['产品'])}",
        f"- **选定方案**：{safe(rep['选定编号'] or '未选定')}",
        f"- **自动自检结论**：**{safe(rep['自检结论'])}**（阻断 {len(rep['阻断项'])} 项 / 提醒 {len(rep['提醒项'])} 项）",
        '',
        '## 一、自动自检结果',
        '',
    ]
    if rep['阻断项']:
        lines += ['### 阻断项（须先修复或由用户确认回退）', '']
        for b in rep['阻断项']:
            lines.append(f"- **[{safe(b.get('关联阶段', '待定'))}] {safe(b['项目'])}**：{safe(b['说明'])}")
        lines.append('')
    if rep['提醒项']:
        lines += ['### 提醒项（需人工或原软件复核）', '']
        for w in rep['提醒项']:
            lines.append(f"- **{safe(w['项目'])}**：{safe(w['说明'])}")
        lines.append('')
    if not rep['阻断项'] and not rep['提醒项']:
        lines += ['- 自动自检未发现异常，可直接进入用户检查。', '']

    if rep.get('交付文件预检'):
        df = rep['交付文件预检']
        lines += [
            '## 二、交付区文件预检明细',
            '',
            f"- 交付目录：`{safe(df['交付根目录'])}`（正式文件 {df['正式文件数']} 个，跳过 {len(df['已跳过文件'])} 个）",
            '',
        ]
        for fr in df['文件预检明细']:
            lines.append(f"- **[{fr['状态']}] `{safe(fr['路径'])}`**（{fr['类型']}）：{safe('；'.join(fr['详情']))}")
        lines.append('')

    lines += ['## 三、用户检查清单', '']
    for item in rep['用户检查清单']:
        lines.append(f"- **{safe(item['检查项'])}**：{safe(item['说明'])}")
    lines += [
        '',
        '## 四、用户检查反馈说明',
        '',
        '- 若检查 **通过**：确认通过，按需启用安全打包生成本地待复核 ZIP。',
        '- 若检查 **不通过**：系统将询问选择 **「修改」** 或 **「重做」**，并确认重新定位的流程位置（`STEP-03` 至 `T7`），按用户选择继续流程。',
        '',
        '## 五、检查边界',
        '',
    ]
    lines.extend(f'- {safe(b)}' for b in rep['边界说明'])
    return '\n'.join(lines) + '\n'


def render_feedback_markdown(res):
    def safe(x):
        return str(x).replace('|', '｜').replace('\n', ' ')

    lines = [
        f"# {safe(res['项目'])} · 第 {res['检查轮次']} 轮用户检查与流程流转",
        '',
        f"- **用户检查结论**：**{safe(res['用户检查结论'])}**",
        f"- **当前流程状态**：{safe(res['流程状态'])}",
    ]
    if res.get('用户意见'):
        lines.append(f"- **用户意见**：{safe(res['用户意见'])}")
    lines.append('')

    if res.get('需要继续询问'):
        ask = res['待用户决策']
        lines += [
            '## 待用户选择（修改或重做 + 流程定位）',
            '',
            f"### 1. {safe(ask['问题1_处理方式']['问题'])}",
            '',
        ]
        for opt in ask['问题1_处理方式']['选项']:
            lines.append(f"- **{opt['值']}**：{safe(opt['说明'])}")
        lines += ['', f"### 2. {safe(ask['问题2_重新定位流程位置']['问题'])}", '', '**推荐定位**：', '']
        for rec in ask['问题2_重新定位流程位置']['推荐定位']:
            lines.append(f"- **`{rec['编号']}` · {safe(rec['名称'])}**（{safe(rec['推荐依据'])}）")
        lines += ['', '**全部可选流程位置**：', '']
        for st in ask['问题2_重新定位流程位置']['全部可选位置']:
            lines.append(f"- `{st['编号']}` · {safe(st['名称'])}：{safe(st['说明'])}")
    elif res['用户检查结论'] == '通过':
        lines += ['## 放行与打包结果', '', f"- {safe(res['后续动作'])}"]
        if res.get('打包结果'):
            pk = res['打包结果']
            lines.append(f"- 压缩包：`{safe(pk['压缩包路径'])}`（收录 {pk['收录文件数']} 个正式文件，排除 {len(pk['已排除项'])} 个参考/临时文件）")
    else:
        rel = res['重新定位']
        lines += [
            '## 重新定位与续跑计划',
            '',
            f"- **处理方式**：**{safe(res['处理方式'])}**",
            f"- **目标流程位置**：`{rel['目标节点']}` · {safe(rel['节点名称'])}",
            f"- **受影响下游**：{' → '.join(rel['受影响下游'])}",
            f"- **下一检查轮次**：第 {rel['下一检查轮次']} 轮",
            '',
            '### 续跑步骤',
            '',
        ]
        lines.extend(f'- {safe(s)}' for s in res['续跑步骤'])

    if res.get('历史记录'):
        lines += ['', '## 检查流转历史', '']
        for h in res['历史记录']:
            extra = f"，方式：{h['处理方式']} → 定位：{h['重新定位']}" if h.get('重新定位') else ''
            lines.append(f"- 第 {h['轮次']} 轮：{h['结论']}{extra}" + (f"（意见：{safe(h['意见'])}）" if h.get('意见') else ''))

    return '\n'.join(lines) + '\n'


def write_selfcheck(rep, out):
    out = Path(out)
    if route._inside(out, scope.LIB):
        raise ValueError('禁止将自检报告写入设计资源库目录，请在库外路径输出')
    out.mkdir(parents=True, exist_ok=False)
    (out / '自检与检查单.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2, allow_nan=False), 'utf8')
    (out / '自检与检查单.md').write_text(render_selfcheck_markdown(rep), 'utf8')
    return out


def write_feedback(res, out):
    out = Path(out)
    if route._inside(out, scope.LIB):
        raise ValueError('禁止将用户检查结果写入设计资源库目录，请在库外路径输出')
    allow_pack_dir = bool(res.get('打包结果'))
    if not allow_pack_dir or (out / '检查流转.json').exists():
        out.mkdir(parents=True, exist_ok=False)
    else:
        out.mkdir(parents=True, exist_ok=True)
    (out / '检查流转.json').write_text(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False), 'utf8')
    (out / '检查流转.md').write_text(render_feedback_markdown(res), 'utf8')
    return out


_AGENT_APPROVER_WORDS = ('agent', 'assistant', 'ai', '自动', '系统', 'system', 'bot', 'auto')
_VALID_STAGES_20 = ('规划', '设计', '打样', '生产')
_STAGE_ORDER = {s['编号']: idx for idx, s in enumerate(STAGES)}


def bind_user_decision(
    check_report,
    verdict,
    user_reply,
    approver='用户',
    factory_signoff=None,
    stage='设计',
):
    """20-1 / 20-2: Bind real-user inspection decision to exact report digest & file hashes.

    - Strictly blocks Agent/automated self-approval.
    - Without an actual deliverables scan, only '规划' stage is permitted.
    - Separates user visual/design sign-off from factory physical sample sign-off.
    """
    if not isinstance(check_report, dict):
        raise ValueError('自检报告格式无效')
    if verdict not in VALID_VERDICTS:
        raise ValueError(f'无效的用户结论：{verdict}')
    if stage not in _VALID_STAGES_20:
        raise ValueError(f'无效的检查阶段：{stage}，仅支持：{"/".join(_VALID_STAGES_20)}')

    who = str(approver or '').strip()
    if not who or any(w in who.lower() for w in _AGENT_APPROVER_WORDS):
        raise ValueError(f'禁止由 Agent 或自动脚本代填用户签核（当前签署方：{who or "空"}）')
    reply_text = str(user_reply or '').strip()
    if not reply_text:
        raise ValueError('必须保留用户原始回复内容作为签核依据')

    deliver_info = check_report.get('交付文件预检') or {}
    file_hashes = dict(deliver_info.get('文件SHA256') or {})
    if not file_hashes and stage != '规划':
        raise ValueError(f'缺少实际交付文件目录时仅允许「规划」阶段检查，禁止签核「{stage}」阶段')

    if verdict == '通过' and stage != '规划':
        if check_report.get('阻断项') or deliver_info.get('阻断项'):
            raise ValueError('当前存在未解决阻断项，禁止放行通过')

    factory_ok = bool(isinstance(factory_signoff, dict) and factory_signoff.get('已回签'))
    if stage == '生产' and verdict == '通过' and not factory_ok:
        raise ValueError('用户展示/设计确认不能替代厂方打样回签，缺工厂回签不得放行生产阶段')

    return {
        '阶段': stage,
        '用户检查结论': verdict,
        '签署方': who,
        '用户回复原文': reply_text,
        '用户签核有效': verdict == '通过',
        '工厂打样回签完成': factory_ok,
        '工厂回签记录': factory_signoff if isinstance(factory_signoff, dict) else None,
        '自检摘要': production.digest(check_report),
        '项目摘要': check_report.get('项目摘要'),
        '绑定文件摘要': file_hashes,
        '绑定时间': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }


def invalidate_signoffs_on_change(signoff_map, changed_items, dependency_graph):
    """20-3: Selectively revoke only directly changed items and downstream dependents.

    Unaffected sign-offs remain preserved; old sign-offs cannot be reused for publish
    until revoked items are re-verified and re-approved.
    """
    changed = {str(x) for x in (changed_items or [])}
    # Build reverse adjacency: upstream -> set of downstream artifacts
    reverse_deps = {}
    for artifact, upstreams in (dependency_graph or {}).items():
        for up in (upstreams or []):
            reverse_deps.setdefault(str(up), set()).add(str(artifact))

    revoked = set(changed)
    queue = list(changed)
    while queue:
        cur = queue.pop(0)
        for nxt in reverse_deps.get(cur, ()):
            if nxt not in revoked:
                revoked.add(nxt)
                queue.append(nxt)

    revoked_list = sorted(k for k in (signoff_map or {}) if k in revoked)
    preserved_list = sorted(k for k in (signoff_map or {}) if k not in revoked)

    stages_hit = []
    for k in revoked_list:
        st = (signoff_map.get(k) or {}).get('stage')
        if st in _STAGE_ORDER:
            stages_hit.append((_STAGE_ORDER[st], st))
    earliest = min(stages_hit)[1] if stages_hit else None

    updated = {}
    for k, meta in (signoff_map or {}).items():
        row = dict(meta or {})
        if k in revoked:
            row['status'] = '已撤销待重检'
        updated[k] = row

    return {
        'changed_items': sorted(changed),
        'revoked': revoked_list,
        'preserved': preserved_list,
        'earliest_rework_stage': earliest,
        'can_publish_with_old_signoff': len(revoked_list) == 0,
        'updated_signoffs': updated,
    }

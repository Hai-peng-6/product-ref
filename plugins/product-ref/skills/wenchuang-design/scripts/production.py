"""Selected delivery profile, production evidence and preflight."""
from pathlib import Path
from xml.etree import ElementTree as ET
import hashlib, ipaddress, json, math, re, struct, urllib.parse, urllib.request, zipfile, datetime
import geometry
from geometry import require

PROOF_MODES = ('零件拆分', '工艺分层')
LAYER_LEVELS = ('L1', 'L2', 'L3')
VISIBILITY_STATES = ('可见', '被挡', '未知')
BASIS_KINDS = ('原文明确要求', '案例参考', '设计判断')
D13_DELIVERY_MODES = ('独立文件', '母版图层组', '画板', '页面')
CONSISTENCY_DIMS = ('款数', '件数', '轮廓', '纹样', '颜色材质', '文字方向', '比例', '装配关系')
DIE_MARK_ELEMENTS = ('外切', '内孔', '折压', '糊口', '禁印', '出血', '方向')
DIE_BASIS_TYPES = ('厂模', '核准实尺', '参考稿待厂核准')
PS_PURPOSES = ('正式交付', '内部工作稿')
LIB_REF_RE = re.compile(r'^(LIB|DOC|WEB|SPEC)-\d{3}\b')
URL_IN_TEXT_RE = re.compile(r'https?://[^\s,，；;)\]>]+', re.I)
PLACEHOLDER_HOSTS = {'example.com', 'www.example.com', 'example.org', 'example.net', 'localhost', '127.0.0.1', 'test.com', 'demo.com'}
PENDING_RE = re.compile(r'待核|未确认|待定|待补|待查')
AGENT_ACTOR_RE = re.compile(r'^(agent|ai|bot|auto|assistant|自动|脚本|模型|系统|助手)$', re.I)
TEXT_ONLY_TOOL_RE = re.compile(r'文生图|text2img|txt2img|纯文字|主体抠图|直接裁切|裁片|脚本绘制', re.I)
BG_PROP_RE = re.compile(r'桌面|人手|场景道具|摄影棚|拍摄背景|道具背景')
REF_LAYER_RE = re.compile(r'^(参考底图|底图|原始效果图|SOURCE_SPLIT|主体自动抠图)$', re.I)
MIN_ART_SHORT_SIDE_PX = 64
MIN_ART_DPI = 150.0
ART_RASTER_EXTS = ('.png', '.jpg', '.jpeg', '.webp', '.tif', '.tiff')


def digest(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def normalize(ctx):
    ctx = dict(ctx or {})
    for k, alias in [('有成品图','有无成品图'),('有包装原版','有无工厂原版')]:
        if alias in ctx:
            require(ctx.setdefault(k,ctx[alias])==ctx[alias],k+' 前后冲突')
        if k in ctx:
            require(type(ctx[k]) is bool,k+' 须为 true 或 false')
    for stage,v in (ctx.get('独立要求') or {}).items():
        k = stage+'独立要求'
        require(ctx.setdefault(k,v)==v,k+' 前后冲突')
    return ctx


def profile(d,tasks,selected,context):
    params = {k:v.get('值','') for k,v in d.get('参数',{}).items() if v.get('状态')!='不适用'}
    extra=d.get('追加格式',[])
    require(isinstance(extra,list) and all(fmt in FORMATS for fmt in extra),'追加格式须为格式数组')
    if extra:
        params['交付格式']='、'.join([str(params.get('交付格式',''))]+extra).strip('、')
    stages = {t['编号'] for t in tasks}
    ctx = normalize(context)
    choices = d.get('交付选择',[])+ctx.get('交付选择',[])
    require(isinstance(choices,list) and all(v in ('分解图','刀版图','包装','印刷','分层PSD') for v in choices),'交付选择须为分解图、刀版图、包装、印刷、分层PSD 的数组')
    info = ' '.join(str(params.get(k,'')) for k in ('产品','形状','工艺','结构','包装','交付格式'))
    selected_plan = next((p for p in d.get('方案',[]) if p.get('编号')==selected),{})
    info += ' '+str(selected_plan.get('工艺',''))
    package = '包装' in choices or ('T6' in stages and str(params.get('包装','')).strip() not in ('','无','无包装','不需要','不适用'))
    split = '分解图' in choices or 'T4' in stages or bool(re.search('分解图|爆炸图|分件|滑轨|滑槽|套装|组装|装配|机关|内衬|拼图',info))
    die = '刀版图' in choices or any('刀' in rule.get('制作部分','') for t in tasks for rule in t.get('命中的规范依据',[])) or bool(re.search(r'刀[版板模线]|镂空|模切|滑槽|滑轨|开槽|开窗|冲切|折盒|内衬|吊卡|DXF',info,re.I))
    print_job = '印刷' in choices or 'T2' in stages or bool(re.search('印刷|彩印',info))
    layers = split or '分层PSD' in choices or bool(re.search('插画|分层PSD',info,re.I))
    raw = str(d.get('原文',''))
    scale = re.search(r'0\s*[-—–~至到]\s*(\d+)\s*(cm|mm|厘米|毫米)',raw,re.I)
    span = ctx.get('刻度跨度mm') or (int(scale[1])*(10 if scale[2].lower() in ('cm','厘米') else 1) if scale and '尺' in info and '刻度' in info else None)
    spec = str(params.get('分件尺寸',''))
    pin = re.search(r'徽章\s*[ØΦφ∅直径 ]+([\d.]+)[^；;]*?[×x]\s*(\d+)\s*[）)]',spec)
    card = re.search(r'NFC[^0-9；;]*([\d.]+)\s*[×x]\s*([\d.]+)',spec,re.I)
    base = f"选定 {selected}，{params.get('产品','')}，主题 {params.get('主题','')}，成品尺寸 mm {params.get('尺寸','待核')}，分件 {spec}，材质 {params.get('材质','')}，工艺 {params.get('工艺','')}，包装 {params.get('包装','')}。"
    if span:
        base += f'量程 0–{span} mm，留出刻度区，数字与每毫米刻线后续精确矢量绘制。'
    common = base+'必须加载已确认原图作为图像条件，逐款锁定轮廓、花纹、配色、IP、正反方向、文字位置、孔槽和数量。遮挡及原图与参数冲突处单列待核，不臆造。禁止改款、拼贴主视觉、增删配件或生成假字。'
    jobs = {}
    if split:
        jobs['分解图'] = common+'按实际 BOM 生成人工可复装的分解图，等比例正投影分件排开，互不遮挡。另示沿装配轴展开的层序、定位基准、结合面、固定件和运动避让，保留原图对照。'
    if die:
        jobs['刀版图'] = common+'以原图、已核分件和可用厂模为条件，另行生成无透视白底刀版预览。区分外切、内孔、压痕、粘口、出血和禁印区，保持折叠关系与定位基准。不含棚拍背景。此图仅供核对，尺寸回到厂模和工程参数。'
    if jobs:
        for kind in jobs:
            jobs[kind]+=' 选定构图 '+str(selected_plan.get('构图',''))+'。保留 '+str(d.get('风格',{}).get('保留',[]))+'。禁用 '+str(d.get('风格',{}).get('禁用',[]))+'。'
    return {'方案':selected,'项目摘要':digest(d),'指定格式':params.get('交付格式',''),'分层PSD':layers,
            '卡套':bool(re.search('卡套(?!装)',str(params.get('产品','')))),'印刷':print_job,'包装':package,'生图任务':jobs,'刻度跨度mm':span,
            '徽章槽':[float(pin[1]),int(pin[2])] if pin and '内衬' in info else None,
            '卡片mm':[float(card[1]),float(card[2])] if card else None}


def template(profile):
    return {
        '项目摘要': profile['项目摘要'],
        '方案': profile['方案'],
        '原图': '',
        '输入锁定': {
            '款号清单': ['SKU-01'],
            '分层等级': 'L2',
            '等级调整理由': '',
            'L2依据': [{
                '对象': '',
                '处理方式': '分开',
                '理由': '',
                '来源定位': '',
                '依据性质': '原文明确要求',
                '验证动作': '',
            }],
            '零件清单': [{
                '编号': 'P01',
                '款号': 'SKU-01',
                '名称': '',
                '数量': 1,
                '可见状态': '可见',
                '结构说明': '',
                '是否背景道具': False,
            }],
            '画面清单': [{
                '编号': 'D13-01',
                '款号': 'SKU-01',
                '部件': '',
                '面别': '正面',
                '名称': '',
                '可见状态': '可见',
                '交付形式': '独立文件',
                '目标文件': '',
                '定位图层': '',
                '目标尺寸mm': [],
                '对照记录': '',
                '人工复核记录': None,
            }],
            '禁止变化项': ['主体轮廓', '核心纹样', '文字内容与方向'],
            '推定区域': [],
        },
        '生图': {
            k: {
                '图片': '',
                '工具': '',
                '支持参考图': True,
                '任务号': '',
                '工作流': '',
                '运行记录': '',
                '输出节点': '',
                '输出序号': '',
                '完成时间': '',
                '输入原图SHA256': '',
                '输出SHA256': '',
                '一致性核验': {
                    '实测款数': 0,
                    '实测件数': 0,
                    '核对维度': {dim: {'结论': '', '说明': ''} for dim in CONSISTENCY_DIMS},
                    '差异清单': [],
                    '用户已确认': False,
                    '确认人': '',
                    '确认时间': '',
                    '确认目标SHA256': '',
                },
            } for k in profile['生图任务']
        },
        'PS': {
            '用途': '正式交付' if profile.get('分层PSD') else '内部工作稿',
            '分解图SHA256': '',
            'PSD': '',
            '保存时间': '',
            '图层映射': [{
                '清单编号': 'P01',
                '图层': '',
                '零件': '',
                '区域px': [],
                '数量': 1,
                '材质与尺寸': '',
                '连接与公差': '',
            }],
            '可编辑性验收': {
                '关闭参考底图完整': False,
                '无底图垫底掩盖': False,
                '元素替换验证': {'目标': '', '结论': '', '说明': ''},
                '单显移动验证': {'目标': '', '结论': '', '说明': ''},
                '产品抠图与D13分别验收': False,
                '验收说明': '',
            },
        },
        '刀版': {
            '依据类型': '厂模',
            '依据': '',
            '矢量文件': [],
            '刀版图SHA256': '',
            '预览核对': {
                '无透视白底': False,
                '已标注要素': ['外切', '方向'],
                '层序与折叠装配核对': '',
                '仅作预览非尺寸来源': False,
            },
        },
        '复核': {
            '复核人': '',
            '逐件对图记录': '',
            '复装与可行性记录': '',
            '印前套准记录': '',
            '未决项': [],
        },
        '文件SHA256': {},
    }


def psd_layers(path):
    with path.open('rb') as f:
        def read(fmt):
            return struct.unpack('>'+fmt,f.read(struct.calcsize('>'+fmt)))
        sig,ver,_,channels,h,w,depth,mode = read('4sH6sHIIHH')
        require(sig==b'8BPS' and ver==(2 if path.suffix.lower()=='.psb' else 1) and min(w,h,channels)>0,'PSD/PSB 文件头错误')
        wide = 'Q' if ver==2 else 'I'
        for i in range(2):
            f.seek(read('I')[0],1)
        size = read(wide)[0]
        require(size and f.tell()+size<path.stat().st_size,'缺图层或文件截断')
        block = read(wide)[0]
        end = f.tell()+block
        require(0<block<=size,'请导出可检查图层的分层 PSD（建议 8 位）')
        count = abs(read('h')[0])
        layers = []
        for i in range(count):
            y,x,b,r,n = read('iiiiH')
            lengths = [read('h'+wide)[1] for _ in range(n)]
            key,blend,opacity,clip,flags,pad,extra = read('4s4sBBBBI')
            stop = f.tell()+extra
            require(key==b'8BIM' and stop<=end,'PSD 图层记录损坏')
            for j in range(2):
                f.seek(read('I')[0],1)
            length = read('B')[0]
            name = f.read(length).decode('gb18030','replace')
            f.seek((-(1+length))%4,1)
            while f.tell()+12<=stop:
                signature,tag,sz = read('4s4sI')
                if signature!=b'8BIM' or sz>stop-f.tell():
                    break
                if tag==b'luni' and 4<=sz<=65536:
                    data=f.read(sz)
                    name=data[4:4+2*int.from_bytes(data[:4],'big')].decode('utf-16-be','replace')
                else:
                    f.seek(sz,1)
                if sz%2:
                    f.seek(1,1)
            f.seek(stop)
            if r>x and b>y and opacity and any(l>2 for l in lengths):
                layers.append(name)
        return layers


FORMATS = 'PDF CDR PSD PSB AI DXF SVG OBJ BLEND FBX STL PNG JPG JPEG TIFF TIF WEBP DOCX PPTX XLSX EPS STEP STP GLB'.split()
ALIASES = {'JPEG':'JPG','TIF':'TIFF','STP':'STEP'}


def requirements(text):
    text = str(text or '').upper()
    rx = r'(?<![A-Z])('+'|'.join(FORMATS)+r')(?![A-Z])'
    prev = 0
    groups = []
    for t in re.finditer(rx,text):
        gap = text[prev:t.start()].strip()
        prev = t.end()
        if re.search(r'(不要|不交付|无需|不含|排除|不需要|不接受)\s*$',gap):
            continue
        if not groups or not re.fullmatch(r'(或|或者|或是|/|／|二选一|OR)',gap):
            groups.append(set())
        groups[-1].add(ALIASES.get(t[1],t[1]))
    return groups


def format_check(path):
    ext = path.suffix[1:].upper()
    with path.open('rb') as f:
        head = f.read(4096)
    require(head,'空文件')
    require(ext in FORMATS+['MD','TXT','CSV','MTL','JSON'],'未支持的交付格式，请移出交付区或确认格式')
    if ext=='CDR':
        if head.startswith(b'PK'):
            with zipfile.ZipFile(path) as z:
                require(any(n.lower() in ('content/root.dat','content/riffdata.cdr','content/riffdata.cdrx') and z.getinfo(n).file_size>12 for n in z.namelist()),'非 CDR 工程容器')
        else:
            require(head[:4]==b'RIFF' and head[8:11]==b'CDR' and len(head)>16 and int.from_bytes(head[4:8],'little')+8==path.stat().st_size,'非 CDR 文件')
    elif ext in ('PSD','PSB'):
        names=psd_layers(path)
        require(len(names)>=2,'未找到至少两个有像素记录的图层')
    elif ext in ('PDF','AI','EPS'):
        require(head.startswith((b'%PDF-',b'%!PS-Adobe') if ext!='PDF' else b'%PDF-'),'文件头无效')
    elif ext in ('PNG','JPEG','JPG','TIF','TIFF','WEBP'):
        from PIL import Image
        with Image.open(path) as im:
            require(ALIASES.get(im.format,im.format)==ALIASES.get(ext,ext),'图片与扩展名不符')
            im.verify()
        with Image.open(path) as im:
            im.load()
    elif ext=='DXF':
        _,errs=geometry.dxf_data(path)
        require(not errs,'；'.join(sorted(errs)))
    elif ext in ('DOCX','PPTX','XLSX'):
        with zipfile.ZipFile(path) as z:
            require({'DOCX':'word/document.xml','PPTX':'ppt/presentation.xml','XLSX':'xl/workbook.xml'}[ext] in z.namelist(),'Office 容器不完整')
    elif ext=='OBJ':
        text=path.read_text('utf-8-sig')
        require(re.search(r'(?m)^v\s+[-.\d]',text) and re.search(r'(?m)^f\s+\d',text),'OBJ 缺顶点或面')
    elif ext in ('GLB','STEP','STP','BLEND','FBX'):
        require(head.startswith({'GLB':b'glTF','STEP':b'ISO-10303','STP':b'ISO-10303','BLEND':(b'BLENDER',b'\x28\xb5\x2f\xfd',b'\x1f\x8b'),'FBX':(b'Kaydara FBX Binary',b'; FBX')}[ext]),'文件头不匹配')
    elif ext=='STL':
        require(head.lstrip().startswith(b'solid') or len(head)>=84 and 84+50*int.from_bytes(head[80:84],'little')==path.stat().st_size,'STL 无效')
    elif ext=='JSON':
        json.loads(path.read_text('utf-8-sig'))
    elif ext in ('TXT','MD','CSV','MTL'):
        require(b'\0' not in head and not head.startswith(b'MZ'),'非文本文件')

def _parse_tz_time(s, label='时间'):
    require(isinstance(s, str) and s.strip(), f'缺少{label}')
    t = datetime.datetime.fromisoformat(s.strip())
    require(t.tzinfo is not None, f'{label}请注明时区，如 +08:00')
    return t


def _valid_basis_locator(loc):
    if not isinstance(loc, str):
        return False
    text = loc.strip()
    if not text or PENDING_RE.search(text):
        return False
    if LIB_REF_RE.match(text):
        rest = LIB_REF_RE.sub('', text, count=1).strip(' ：:·-—()（）[]')
        return len(rest) >= 2
    m = URL_IN_TEXT_RE.search(text)
    if m:
        parsed = urllib.parse.urlparse(m.group(0))
        host = (parsed.hostname or '').lower()
        return bool(host and '.' in host and host not in PLACEHOLDER_HOSTS)
    return False


def verify_input_lock(data, need_split=False, need_die=False):
    """16-1 / 16-2 / 03-1: verify locked SKU list, L2 splitting basis, physical parts, D13 artworks, and provisional areas."""
    lock = data.get('输入锁定')
    require(isinstance(lock, dict), '缺少 16-1 输入锁定记录（须锁定款号、L2依据、零件与 D13 画面双清单及禁止变化项）')

    skus = lock.get('款号清单')
    require(isinstance(skus, list) and len(skus) >= 1 and all(isinstance(s, str) and s.strip() for s in skus),
            '16-1 缺少有效款号清单')
    sku_list = [s.strip() for s in skus]
    require(len(set(sku_list)) == len(sku_list), '16-1 款号清单存在重复')
    sku_set = set(sku_list)

    level = str(lock.get('分层等级') or '').strip()
    require(level in LAYER_LEVELS, '03-1 分层等级须为 L1、L2 或 L3（默认 L2）')
    if level != 'L2':
        adj = str(lock.get('等级调整理由') or '').strip()
        require(adj and not PENDING_RE.search(adj), f'03-1 调整分层等级为 {level} 须写明具体依据理由')

    basis_list = lock.get('L2依据')
    if need_split or basis_list is not None:
        require(isinstance(basis_list, list) and len(basis_list) >= 1,
                '03-1 / 16-1 缺少可复核的 L2 分层依据（须引用资料库原件定位或真实网页出处）')
        for b in basis_list:
            require(isinstance(b, dict), 'L2 依据项须为对象')
            require(str(b.get('对象') or '').strip() and b.get('处理方式') in ('分开', '合并')
                    and str(b.get('理由') or '').strip() and b.get('依据性质') in BASIS_KINDS
                    and str(b.get('验证动作') or '').strip(),
                    'L2 依据须写明对象、处理方式（分开/合并）、理由、依据性质与验证动作 ' + str(b))
            require(not any(PENDING_RE.search(str(b.get(k) or '')) for k in ('对象', '理由', '验证动作')),
                    'L2 依据仍含待核或未确认内容，暂停放行')
            require(_valid_basis_locator(b.get('来源定位')),
                    'L2 依据来源定位不可复核（须提供 LIB/DOC/WEB/SPEC 编号+章节页行，或真实可访问 URL，禁止编造或留空）')

    forbid = lock.get('禁止变化项')
    require(isinstance(forbid, list) and len(forbid) >= 1 and all(isinstance(x, str) and x.strip() and not PENDING_RE.search(x) for x in forbid),
            '16-1 须明确列出禁止变化项')

    raw_parts = lock.get('零件清单')
    part_index = {}
    total_part_qty = 0
    if need_split or (isinstance(raw_parts, list) and raw_parts):
        require(isinstance(raw_parts, list) and len(raw_parts) >= 1, '16-1 / 16-2 缺少产品零件清单')
        for p in raw_parts:
            require(isinstance(p, dict), '零件清单项须为对象')
            pid = str(p.get('编号') or '').strip()
            pname = str(p.get('名称') or '').strip()
            psku = str(p.get('款号') or '').strip()
            pqty = p.get('数量')
            pvis = str(p.get('可见状态') or '').strip()
            pdesc = str(p.get('结构说明') or '').strip()
            require(pid and pid not in part_index and pname and psku in sku_set
                    and type(pqty) is int and pqty > 0 and pvis in VISIBILITY_STATES and pdesc,
                    '零件清单缺少编号、款号、名称、正整数数量、可见状态或结构说明 ' + str(p))
            require(p.get('是否背景道具') is not True and not BG_PROP_RE.search(pname),
                    f'16-2 不得将背景道具或拍摄场景（{pname}）计入产品零件清单')
            if pvis in ('被挡', '未知'):
                rec = str(p.get('确认记录') or '').strip()
                require(p.get('用户已确认') is True and rec and not PENDING_RE.search(rec),
                        f'16-1 零件 {pid}（{pname}）处于「{pvis}」状态，未经用户确认不得作为原图事实放行')
            part_index[pid] = {
                '编号': pid, '款号': psku, '名称': pname, '数量': pqty,
                '可见状态': pvis, '结构说明': pdesc,
            }
            total_part_qty += pqty

    raw_arts = lock.get('画面清单')
    require(isinstance(raw_arts, list) and len(raw_arts) >= 1,
            '16-1 / 16-2 / D13 缺少核心画面与分件原稿清单，不得跳过 D13 独立纹样')
    art_index = {}
    covered_skus = set()
    for a in raw_arts:
        require(isinstance(a, dict), 'D13 画面清单项须为对象')
        aid = str(a.get('编号') or '').strip()
        asku = str(a.get('款号') or '').strip()
        apart = str(a.get('部件') or '').strip()
        aside = str(a.get('面别') or '').strip()
        aname = str(a.get('名称') or '').strip()
        avis = str(a.get('可见状态') or '').strip()
        amode = str(a.get('交付形式') or '').strip()
        atarget = str(a.get('目标文件') or '').strip()
        alayer = str(a.get('定位图层') or '').strip()
        require(aid and aid not in art_index and asku in sku_set and apart and aside and aname
                and avis in VISIBILITY_STATES and amode in D13_DELIVERY_MODES and atarget,
                'D13 画面清单缺少编号、款号、部件、面别、名称、可见状态、交付形式或目标文件 ' + str(a))
        if amode != '独立文件':
            require(alayer, f'D13 画稿 {aid} 共用母版（{amode}）时须写明定位图层/画板/页面名称')
        if avis in ('被挡', '未知'):
            rec = str(a.get('确认记录') or '').strip()
            require(a.get('用户已确认') is True and rec and not PENDING_RE.search(rec),
                    f'16-1 / 03-2 D13 画稿 {aid}（{aname}）存在「{avis}」区域，未经用户确认不得作为最终画稿交付')
        art_index[aid] = {
            '编号': aid, '款号': asku, '部件': apart, '面别': aside, '名称': aname,
            '可见状态': avis, '交付形式': amode, '目标文件': atarget, '定位图层': alayer,
            '目标尺寸mm': a.get('目标尺寸mm'), '对照记录': a.get('对照记录'),
            '人工复核记录': a.get('人工复核记录'),
        }
        covered_skus.add(asku)
    require(covered_skus == sku_set,
            f'D13 画面清单遗漏已锁定款号（缺 {sorted(sku_set - covered_skus)}），不得以合照代替逐款独立画稿')

    provisional = lock.get('推定区域', [])
    require(isinstance(provisional, list), '推定区域须为数组')
    for est in provisional:
        require(isinstance(est, dict) and str(est.get('区域') or '').strip() and str(est.get('原因') or '').strip(),
                '推定区域须写明区域与原因')
        crec = str(est.get('确认记录') or '').strip()
        require(est.get('用户已确认') is True and crec and not PENDING_RE.search(crec),
                f'16-2 存在未经用户确认的推定区域（{est.get("区域")}），暂停放行')

    return {
        '款号集合': sku_set,
        '分层等级': level,
        '零件索引': part_index,
        '零件总数': total_part_qty,
        '画面索引': art_index,
    }


def verify_job_capability_and_consistency(job_name, item, lock_info, out_sha, completed_dt):
    """16-1 & 16-3: enforce reference-capable tool and user-confirmed 8-dimension consistency check."""
    tool = str(item.get('工具') or '').strip()
    require(item.get('支持参考图') is not False and not TEXT_ONLY_TOOL_RE.search(tool),
            f'16-1 / 16-3 {job_name} 所用工具「{tool}」不支持参考图或属裁片/文生图替代，禁止放行')
    chk = item.get('一致性核验')
    require(isinstance(chk, dict), f'16-3 {job_name} 缺少一致性核验记录')
    dims = chk.get('核对维度')
    require(isinstance(dims, dict), f'16-3 {job_name} 缺少 8 项一致性核对维度')
    for dim in CONSISTENCY_DIMS:
        row = dims.get(dim)
        require(isinstance(row, dict) and row.get('结论') == '通过'
                and str(row.get('说明') or '').strip() and not PENDING_RE.search(str(row.get('说明'))),
                f'16-3 {job_name} 一致性核对维度「{dim}」未通过或仍待核，须先返工或重生')

    actual_skus = chk.get('实测款数')
    require(type(actual_skus) is int and actual_skus == len(lock_info['款号集合']),
            f'16-3 {job_name} 实测款数（{actual_skus}）与锁定款号数（{len(lock_info["款号集合"])}）不符，疑似错款或漏款')
    if job_name == '分解图' or lock_info['零件总数'] > 0:
        actual_parts = chk.get('实测件数')
        require(type(actual_parts) is int and actual_parts == lock_info['零件总数'],
                f'16-3 {job_name} 实测件数（{actual_parts}）与锁定零件清单总数（{lock_info["零件总数"]}）不符，疑似增件或漏件')

    diffs = chk.get('差异清单', [])
    require(isinstance(diffs, list), f'16-3 {job_name} 差异清单须为数组')
    for df in diffs:
        require(isinstance(df, dict), f'16-3 {job_name} 差异项须为对象')
        note = str(df.get('处理说明') or '').strip()
        require(df.get('已解决') is True and note and not PENDING_RE.search(note),
                f'16-3 {job_name} 存在未解决差异（{df.get("类型") or df.get("说明") or df}），须局部返工或重生后复核')

    require(chk.get('用户已确认') is True, f'16-3 {job_name} 未经用户确认，不得进入 PS 分件或放行')
    actor = str(chk.get('确认人') or '').strip()
    require(actor and not AGENT_ACTOR_RE.fullmatch(actor) and not PENDING_RE.search(actor),
            f'16-3 {job_name} 确认人「{actor}」无效，不得由 Agent 代替用户确认')
    confirm_dt = _parse_tz_time(chk.get('确认时间'), f'{job_name}用户确认时间')
    require(confirm_dt >= completed_dt, f'16-3 {job_name} 用户确认时间早于生图完成时间，请对最新版重新确认')
    require(chk.get('确认目标SHA256') == out_sha,
            f'16-3 {job_name} 用户确认绑定摘要与当前生成图不一致，换图后须重新确认')
    return confirm_dt


def _valid_manual_review(manual):
    if not isinstance(manual, dict) or manual.get('结论') != '通过':
        return False
    reviewer = str(manual.get('复核人') or '').strip()
    note = str(manual.get('记录') or '').strip()
    return bool(reviewer and not AGENT_ACTOR_RE.fullmatch(reviewer) and not PENDING_RE.search(reviewer)
                and note and not PENDING_RE.search(note))


def _art_evidence_ok(art):
    """纹样对照证据 or explicit human review record — a real pattern cannot be auto-proven visually."""
    cmp = str(art.get('对照记录') or '').strip()
    if cmp and not PENDING_RE.search(cmp):
        return True
    return _valid_manual_review(art.get('人工复核记录'))


def verify_d13_deliverables(lock_info, manifest, base, forbidden_shas, psd_cache=None):
    """16-2 / 03-1 / D13: verify every locked D13 artwork is deliverable and not substituted by ref/split/die images.

    P0-2 hardening: beyond file existence & hash match, every artwork is located to a file/page/object,
    checked for valid image content, target-size pixel sufficiency (>= 150 DPI vs 目标尺寸mm), and
    pattern-comparison evidence (对照记录 or an explicit human review record). Anything that cannot
    be auto-confirmed is NOT auto-passed."""
    psd_cache = psd_cache if psd_cache is not None else {}
    for aid, art in lock_info['画面索引'].items():
        target = art['目标文件']
        require(target in manifest, f'D13 画稿 {aid}（{art["名称"]}）指向的文件 {target} 不在交付区中')
        require(manifest[target] not in forbidden_shas,
                f'D13 画稿 {aid}（{art["名称"]}）不得直接以原始效果图、分解拼图或刀版预览充数')
        require(_art_evidence_ok(art),
                f'D13 画稿 {aid}（{art["名称"]}）缺少纹样对照证据或明确人工复核记录，程序无法确认图案内容，禁止直接放行')
        low = target.lower()
        if art['交付形式'] == '独立文件':
            if low.endswith('.svg'):
                pat = geometry.inspect_pattern_svg(base / target, require_pattern=True)
                require(pat['状态'] == '通过', f'D13 矢量画稿 {aid}（{target}）未通过纹样核验：' + '；'.join(pat['问题']))
                size = art.get('目标尺寸mm')
                if isinstance(size, (list, tuple)) and len(size) == 2:
                    tw, th = float(size[0]), float(size[1])
                    require(tw > 0 and th > 0, f'D13 画稿 {aid} 目标尺寸mm 须为正数 [宽, 高]')
                    pw, ph = pat.get('画布mm', [0, 0])
                    require(abs(pw - tw) <= 0.1 and abs(ph - th) <= 0.1,
                            f'D13 矢量画稿 {aid} 画布 {pw:g}×{ph:g} mm 与目标尺寸 {tw:g}×{th:g} mm 不符')
                else:
                    require(_valid_manual_review(art.get('人工复核记录')),
                            f'D13 矢量画稿 {aid} 未声明目标尺寸mm，无法自动核对尺寸，须提供人工复核记录')
                continue
            require(low.endswith(ART_RASTER_EXTS),
                    f'D13 画稿 {aid}（{art["名称"]}）为独立文件时目标须为位图或 SVG 画稿，不得改指印刷 PDF 等其他交付文件（当前：{target}）')
            from PIL import Image
            with Image.open(base / target) as im:
                w, h = im.size
                require(min(w, h) >= MIN_ART_SHORT_SIDE_PX,
                        f'D13 画稿 {aid}（{target}）分辨率 {w}×{h} 过低，疑似占位样件')
                rgb = im.convert('RGB')
                colors = rgb.getcolors(maxcolors=2)
                require(colors is None or len(colors) >= 2,
                        f'D13 画稿 {aid}（{target}）为空白或纯色，未检出有效纹样内容')
            size = art.get('目标尺寸mm')
            if isinstance(size, (list, tuple)) and len(size) == 2:
                tw, th = float(size[0]), float(size[1])
                require(tw > 0 and th > 0, f'D13 画稿 {aid} 目标尺寸mm 须为正数 [宽, 高]')
                dpi = min(w / tw, h / th) * 25.4
                require(dpi >= MIN_ART_DPI - 1e-6,
                        f'D13 画稿 {aid}（{target}）像素 {w}×{h} 对应目标尺寸 {tw:g}×{th:g} mm 仅 {dpi:.1f} DPI，低于 {MIN_ART_DPI:g} DPI 需求')
            else:
                require(_valid_manual_review(art.get('人工复核记录')),
                        f'D13 画稿 {aid} 未声明目标尺寸mm，无法自动核对像素需求，须提供人工复核记录')
        elif art['交付形式'] == '母版图层组' and low.endswith('.psd'):
            names = psd_cache.get(target)
            if names is None:
                names = psd_layers(base / target)
                psd_cache[target] = names
            loc = art['定位图层']
            require(not REF_LAYER_RE.search(loc) and names.count(loc) == 1,
                    f'D13 画稿 {aid} 定位图层「{loc}」在 PSD {target} 中缺失、重复或误指参考底图')
        else:
            require(_valid_manual_review(art.get('人工复核记录')),
                    f'D13 画稿 {aid}（{art["名称"]}）交付形式「{art["交付形式"]}」的目标内容无法自动核验，须提供明确人工复核记录')


def verify_die_section(data, die_job, manifest, base):
    """18-1: verify independent die-line preview checklist and real-scale/factory die master basis."""
    spec = data['刀版']
    require(spec['刀版图SHA256'] == die_job['输出SHA256'] and str(spec.get('依据') or '').strip(),
            '18-1 须记录校准厂模或已确认尺寸、刀版图摘要')
    basis_type = str(spec.get('依据类型') or '').strip()
    require(basis_type in DIE_BASIS_TYPES, '18-1 刀版依据类型须为「厂模」「核准实尺」或「参考稿待厂核准」')
    require(basis_type != '参考稿待厂核准', '18-1 刀版缺少已审核厂模或核准实尺，当前仅可标为参考稿，暂停生产放行')
    require(not re.search(r'生图描边|按预览图|刀版预览|位图描边|待核|待定|未确认', str(spec['依据'])),
            '18-1 刀版尺寸依据不得直接使用生成预览或未核定数据')
    pv = spec.get('预览核对')
    require(isinstance(pv, dict), '18-1 缺少刀版独立带图预览核对记录')
    require(pv.get('无透视白底') is True, '18-1 刀版预览须为无透视白底，不含棚拍背景')
    require(pv.get('仅作预览非尺寸来源') is True, '18-1 须明确确认刀版生成预览不作为尺寸来源')
    marks = pv.get('已标注要素')
    require(isinstance(marks, list) and {'外切', '方向'} <= set(marks) and all(m in DIE_MARK_ELEMENTS for m in marks),
            '18-1 刀版预览已标注要素须至少包含「外切」「方向」，且各项均属规范刀版要素')
    fold_note = str(pv.get('层序与折叠装配核对') or '').strip()
    require(fold_note and not PENDING_RE.search(fold_note), '18-1 缺少刀版层序、折叠与装配核对记录')
    require(spec['矢量文件'] and all(v in manifest and v.lower().endswith(('.cdr', '.pdf', '.svg', '.dxf', '.ai')) for v in spec['矢量文件']),
            '缺少 1:1 矢量刀线文件')
    for rel in spec['矢量文件']:
        if rel.lower().endswith('.svg'):
            require(geometry.svg_data(ET.parse(base / rel).getroot())[2], '刀版 SVG 须有 CUT 轮廓')


def verify_ps_section(ps, split_job, split_completed_dt, split_confirm_dt, lock_info, profile, manifest, base, folder, psd_cache):
    """03-1: verify work vs formal PSD separation, post-confirmation timing, part coverage, and editability checks."""
    purpose = str(ps.get('用途') or '').strip()
    require(purpose in PS_PURPOSES, '03-1 PS 用途须明确标明「正式交付」或「内部工作稿」')
    psd_rel = str(ps.get('PSD') or '').strip()
    require(psd_rel.lower().endswith('.psd'), '缺对应分层 PSD')
    if purpose == '正式交付' or profile.get('分层PSD'):
        require(psd_rel in manifest, '缺对应正式交付分层 PSD')
        psd_path = base / psd_rel
    else:
        psd_path = (folder / psd_rel).resolve()
        require(psd_path.is_file() and psd_path.is_relative_to(folder), '内部工作稿 PSD 须位于核验目录内')

    ps_time = _parse_tz_time(ps.get('保存时间'), 'PS保存时间')
    require(ps['分解图SHA256'] == split_job['输出SHA256'] and ps_time > split_completed_dt and ps_time >= split_confirm_dt,
            '03-1 / 16-3 PS 须在分解图生成并经用户确认后再开展分件')

    names = psd_layers(psd_path)
    psd_cache[psd_rel] = names
    non_ref_layers = [n for n in names if not REF_LAYER_RE.search(n)]
    require(len(non_ref_layers) >= 2, '03-1 关闭参考底图后缺少至少两个可独立编辑的零件或画面图层')

    rows = ps['图层映射']
    require(len(rows) >= 2 and len({r['图层'] for r in rows}) == len(rows), '请逐件映射到不同的 PSD 图层')
    mapped_qty = {}
    valid_ids = set(lock_info['零件索引']) | set(lock_info['画面索引'])
    for row in rows:
        lname = str(row.get('图层') or '').strip()
        require(lname and not REF_LAYER_RE.search(lname), f'03-1 不得将参考底图或自动抠图层（{lname}）冒充可编辑分件图层')
        require(names.count(lname) == 1 and type(row.get('数量')) is int and row['数量'] > 0
                and all(str(row.get(k) or '').strip() for k in ('零件', '材质与尺寸', '连接与公差')),
                '图层与零件、数量、材质尺寸、连接公差不符 ' + str(row))
        ref_id = str(row.get('清单编号') or '').strip()
        require(ref_id in valid_ids, f'16-2 图层映射「{lname}」缺少有效清单编号（须关联锁定零件或 D13 画面编号）')
        if ref_id in lock_info['零件索引']:
            mapped_qty[ref_id] = mapped_qty.get(ref_id, 0) + row['数量']
    for pid, part in lock_info['零件索引'].items():
        require(mapped_qty.get(pid, 0) == part['数量'],
                f'03-1 / 16-2 零件 {pid}（{part["名称"]}）预期 {part["数量"]} 件，PS 图层映射实计 {mapped_qty.get(pid, 0)} 件')

    edit = ps.get('可编辑性验收')
    require(isinstance(edit, dict), '03-1 缺少 PS 可编辑性前置验收记录')
    require(edit.get('关闭参考底图完整') is True and edit.get('无底图垫底掩盖') is True,
            '03-1 须关闭参考底图核对成品完整，禁止以原始效果图垫底掩盖缺件')
    require(edit.get('产品抠图与D13分别验收') is True,
            '03-1 须将产品抠图素材与 D13 平面画稿分别验收')
    for test_key in ('元素替换验证', '单显移动验证'):
        t = edit.get(test_key)
        require(isinstance(t, dict) and str(t.get('目标') or '').strip() and t.get('结论') == '通过'
                and str(t.get('说明') or '').strip() and not PENDING_RE.search(str(t.get('说明'))),
                f'03-1 {test_key} 未通过，须在副本完成替换与单显/移动复原验证')
    enote = str(edit.get('验收说明') or '').strip()
    require(enote and not PENDING_RE.search(enote), '03-1 缺少可编辑性验收说明')


def verify_proof(folder, profile, report):
    base=Path(report['交付根目录'])
    require(folder,'缺制作核验目录 --proof，须保留原图及独立生图过程')
    folder=Path(folder).resolve()
    require(not folder.is_relative_to(base.resolve()),'请将核验资料置于交付区外')
    data=json.loads((folder/'核验.json').read_text('utf-8-sig'))
    require(data['项目摘要']==profile['项目摘要'] and data['方案']==profile['方案'],'核验与选定方案不符')
    def image(rel):
        path=(folder/rel).resolve()
        require(path.is_relative_to(folder) and path.suffix.lower() in ('.png','.jpg','.jpeg','.webp','.tif','.tiff'),'请使用核验目录内的原图或独立生图文件')
        format_check(path)
        return sha(path)
    need_split='分解图' in profile['生图任务']
    need_die='刀版图' in profile['生图任务']
    lock_info=verify_input_lock(data,need_split=need_split,need_die=need_die)
    ref=image(data['原图'])
    ref_name=Path(str(data['原图'])).name
    used={ref}
    jobs=set()
    evidence={}
    completed_times={}
    confirm_times={}
    for job in profile['生图任务']:
        item=data['生图'][job]
        src_path=(folder/item['图片']).resolve()
        h=image(item['图片'])
        require(h not in used and item['输入原图SHA256']==ref and item['输出SHA256']==h and item['工具'].strip() and item['任务号'].strip(),job+'须为独立生成，检查原图、任务编号与图片摘要')
        used.add(h)
        key=(item['工具'],item['任务号'])
        require(key not in jobs,'分解图与刀版图须为独立生图任务')
        jobs.add(key)
        completed_dt=_parse_tz_time(item['完成时间'],job+'完成时间')
        completed_times[job]=completed_dt
        confirm_times[job]=verify_job_capability_and_consistency(job,item,lock_info,h,completed_dt)
        if 'comfy' in item['工具'].lower():
            evidence[job]=verify_comfy_execution(folder,item,ref,h,source_path=src_path,ref_name=ref_name)
        else:
            evidence[job]={
                '工具':item['工具'].strip(),
                '任务号':item['任务号'].strip(),
                '真实执行已验证':False,
                '真实执行验证':'待核（非 ComfyUI 工具仅核对本地原图与输出摘要，无服务端运行历史实证）',
                '视觉一致已证明':False,
                '视觉一致性验证':'程序未证明（须依复核人逐件对图记录与人工目测确认）',
            }
    manifest=report['文件SHA256']
    psd_cache={}
    if need_split:
        verify_ps_section(data['PS'],data['生图']['分解图'],completed_times['分解图'],confirm_times['分解图'],lock_info,profile,manifest,base,folder,psd_cache)
    if need_die:
        verify_die_section(data,data['生图']['刀版图'],manifest,base)
    verify_d13_deliverables(lock_info,manifest,base,used,psd_cache)
    review=data['复核']
    require(review['未决项']==[] and all(review[k].strip() and not PENDING_RE.search(review[k]) for k in ('复核人','逐件对图记录','复装与可行性记录','印前套准记录')),'尚有未决项或缺逐件对图、复装、套准记录')
    require(not AGENT_ACTOR_RE.fullmatch(review['复核人'].strip()),'复核人不得填写为 Agent 或自动脚本')
    require(data['文件SHA256']==manifest,'复核时的文件与本次交付不一致，须对最新版重新签核')
    return {**data,'执行与视觉核验':evidence}


def proof_mode(folder):
    """Read the declared proof mode; unknown or unreadable falls back to the part-split model."""
    try:
        data=json.loads((Path(folder)/'核验.json').read_text('utf-8-sig'))
        mode=str(data.get('核验模式') or '零件拆分').strip()
        return mode if mode in PROOF_MODES else '零件拆分'
    except Exception:
        return '零件拆分'


def verify_layer_proof(folder, profile, report):
    """Alternate exit for products whose decomposition is by print process layer
    (die line / foil / ink / artwork) instead of physical parts — e.g. a saddle-stitched booklet.
    Requires the declared process layers to exist in the delivered PSD with a purpose and a spec.

    P0-1: the layer exit must first honor every confirmed generation task in the project profile.
    A task that demands 分解图 can never be waived by self-reporting 工艺分层; only projects that
    explicitly waived physical disassembly AND do not require 分解图 may use this exit."""
    base=Path(report['交付根目录'])
    require(folder,'缺制作核验目录 --proof，须保留原图与分层记录')
    folder=Path(folder).resolve()
    require(not folder.is_relative_to(base.resolve()),'请将核验资料置于交付区外')
    data=json.loads((folder/'核验.json').read_text('utf-8-sig'))
    require(data.get('核验模式')=='工艺分层','核验模式须为「工艺分层」')

    jobs = set(profile.get('生图任务') or {})
    require('分解图' not in jobs,
            'P0-1 工艺分层出口不得豁免已确认要求的分解图：须按零件拆分模式补齐「生图.分解图」与 PS 分件核验，'
            '或先由用户明确免除实体拆件并在交付选择中移除分解图后再使用本出口')
    for job in jobs:
        require(job in ('分解图', '刀版图'), f'未知生图任务：{job}')

    def time(s):
        t=datetime.datetime.fromisoformat(str(s))
        require(t.tzinfo is not None,'请注明时区，如 +08:00')
        return t
    require(data['项目摘要']==profile['项目摘要'] and data['方案']==profile['方案'],'核验与选定方案不符')
    ref=(folder/str(data['原图'])).resolve()
    require(ref.is_file() and ref.is_relative_to(folder) and ref.suffix.lower() in ('.png','.jpg','.jpeg','.webp','.tif','.tiff'),'请使用核验目录内的原图')
    format_check(ref)
    ref_sha=sha(ref)
    layers=data['工艺层']
    require(isinstance(layers,list) and len(layers)>=2,'工艺层至少两项（如 CUT、FOIL、ART）')
    names=[str(row.get('图层','')).strip() for row in layers]
    require(len(set(names))==len(names) and all(names),'工艺层名称不得重复或为空')
    for row in layers:
        require(all(str(row.get(k,'')).strip() for k in ('作用','规格')),'工艺层须写明作用与规格 '+str(row))
    ps=data['分层文件']
    require(ps.get('PSD') in manifest_names(report) and str(ps['PSD']).lower().endswith('.psd'),'缺对应分层 PSD')
    psd=psd_layers(base/ps['PSD'])
    for n in names:
        require(psd.count(n)==1,'PSD 缺少或重复工艺层 '+n)
    require(time(ps['保存时间']) is not None,'请写明分层保存时间')
    evidence={}
    if '刀版图' in (profile.get('生图任务') or {}):
        lock_info=verify_input_lock(data,need_split=False,need_die=True)
        die_job=(data.get('生图') or {}).get('刀版图')
        require(isinstance(die_job,dict),'03-1 / 18-1 工艺分层不能免除已要求的独立刀版生图，请补充「生图.刀版图」与「刀版」核验')
        die_path=(folder/str(die_job.get('图片') or '')).resolve()
        require(die_path.is_file() and die_path.is_relative_to(folder) and die_path.suffix.lower() in ('.png','.jpg','.jpeg','.webp','.tif','.tiff'),'刀版图须位于核验目录内')
        format_check(die_path)
        die_sha=sha(die_path)
        require(die_sha!=ref_sha and die_job.get('输入原图SHA256')==ref_sha and die_job.get('输出SHA256')==die_sha
                and str(die_job.get('工具') or '').strip() and str(die_job.get('任务号') or '').strip(),
                '刀版图须为独立带图生成，检查原图、任务编号与图片摘要')
        die_dt=_parse_tz_time(die_job.get('完成时间'),'刀版图完成时间')
        verify_job_capability_and_consistency('刀版图',die_job,lock_info,die_sha,die_dt)
        if 'comfy' in str(die_job.get('工具') or '').lower():
            evidence['刀版图']=verify_comfy_execution(folder,die_job,ref_sha,die_sha,source_path=die_path,ref_name=ref.name)
        else:
            evidence['刀版图']={
                '工具':str(die_job['工具']).strip(),
                '任务号':str(die_job['任务号']).strip(),
                '真实执行已验证':False,
                '真实执行验证':'待核（非 ComfyUI 工具仅核对本地原图与输出摘要，无服务端运行历史实证）',
                '视觉一致已证明':False,
                '视觉一致性验证':'程序未证明（须依复核人逐件对图记录与人工目测确认）',
            }
        verify_die_section(data,die_job,report['文件SHA256'],base)
        verify_d13_deliverables(lock_info,report['文件SHA256'],base,{ref_sha,die_sha},{ps['PSD']:psd})
    elif '输入锁定' in data:
        lock_info=verify_input_lock(data,need_split=False,need_die=False)
        verify_d13_deliverables(lock_info,report['文件SHA256'],base,{ref_sha},{ps['PSD']:psd})
    review=data['复核']
    require(review['未决项']==[] and all(str(review[k]).strip() and not PENDING_RE.search(str(review[k])) for k in ('复核人','逐层对图记录','印前套准记录')),'尚有未决项或缺逐层对图、套准记录')
    require(not AGENT_ACTOR_RE.fullmatch(str(review['复核人']).strip()),'复核人不得填写为 Agent 或自动脚本')
    require(data['文件SHA256']==report['文件SHA256'],'复核时的文件与本次交付不一致，须对最新版重新签核')
    return {**data,'执行与视觉核验':evidence} if evidence else data


def manifest_names(report):
    return set(report['文件SHA256'])


def audit(profile,report,proof,tasks=None):
    base=Path(report['交付根目录'])
    files=[base/name for name in report['正式文件列表']]
    def issue(stage,why):
        report['阻断项'].append({'项目':'交付核验 · '+stage,'说明':why,'关联阶段':stage})
    def by(ext):
        return [p for p in files if p.suffix.lower()=='.'+ext]
    if profile['卡套'] and not by('pdf'):
        issue('T2','卡套须交 PDF。')
    if profile['印刷'] and not (by('pdf') or by('cdr')):
        issue('T2','印刷须交 PDF 或分层 CDR，AI、SVG 和位图不能单独代替。')
    if profile['分层PSD'] and not by('psd'):
        issue('T1','缺少 Photoshop 分件 PSD。')
    if '分解图' in profile['生图任务']:
        for path in by('psd'):
            names=psd_layers(path)
            if len(names)<=2 and any('底图' in n for n in names) and any('主体自动抠图' in n for n in names):
                issue('T1',path.name+' 仅有底图和整件抠图，缺逐件图层。')
    if profile['包装'] and not any('07_包装' in p.parts or re.search('包装|背卡|吊卡|礼盒|外盒',p.stem) for p in files if p.suffix.lower() in ('.pdf','.cdr','.svg','.ai','.dxf')):
        issue('T6','缺包装或背卡工程文件，请放入 07_包装 或标明用途。')
    if profile['卡片mm'] and not any(re.search('卡|NFC',p.stem,re.I) for p in by('pdf')+by('cdr')):
        issue('T2','套装缺独立卡片印刷稿，须按分件尺寸检查。')
    svgs={}
    for svg in by('svg'):
        try:
            root=ET.parse(svg).getroot()
            w,h,cuts,ticks,errs=geometry.svg_data(root)
            if cuts:
                svgs[svg]=(w,h,cuts,ticks)
            if profile['徽章槽'] and any('EVA' in e.get('id','').upper() or '内衬' in e.get('id','') for e in root.iter()):
                diameter,num=profile['徽章槽']
                ds=[]
                for g in root.iter():
                    if 'EVA' in g.get('id','').upper() or '内衬' in g.get('id',''):
                        for e in g:
                            if e.tag.split('}')[-1]=='circle' and not g.get('transform') and not e.get('transform'):
                                ds.append(round(2*float(e.get('r'))*w/float(geometry.tokens(root.get('viewBox'))[2]),4))
                if sum(x>=diameter for x in ds)<num:
                    issue('T6',f'内衬圆孔直径 {ds} mm，无法证实能容纳 {num} 枚 Ø{diameter:g} mm 徽章。须逐孔检查装配和取件间隙。')
        except Exception as exc:
            issue('T3',svg.name+' 无法完整校验 '+str(exc))
    span=profile['刻度跨度mm']
    if span and by('svg'):
        if not any(len(t)==span+1 and all(abs(b-a-1)<=0.01 for a,b in zip(t,t[1:])) for _,_,_,t in svgs.values()):
            issue('T3',f'量程 {span} mm 应有 {span+1} 条间距 1 mm 的刻线（含零），当前各刀版识别 {[len(v[3]) for v in svgs.values()]}。请在 SCREEN_TICKS 层重建并实尺校准。')
    if by('svg') and by('dxf'):
        for f in by('dxf'):
            try:
                actual,errs=geometry.dxf_data(f)
                if errs or not any(geometry.compare_geometry(geometry.flip(cuts,h),actual)['一致'] for _,h,cuts,_ in svgs.values()):
                    issue('T3',f.name+' 与 SVG 的 CUT 轮廓、孔槽、圆角或弧槽形状不一致（或存在重复切割）。请从同一母版导出复核。')
            except Exception as exc:
                issue('T3',f.name+' '+str(exc))
    if '刀版图' in profile['生图任务'] and by('svg') and not svgs:
        issue('T3','未找到可核对的 SVG CUT 刀线组。')
    if profile['生图任务'] and not any(p.suffix.lower() in ('.jpg','.png','.jpeg','.webp','.tif','.tiff') for p in files):
        issue('T1','请附选定方案的成品效果图，便于复核分件和矢量稿。')
    if not requirements(profile['指定格式']):
        issue('T7','未识别具体交付格式，请先确认并写入项目参数。')
    if profile['生图任务']:
        try:
            if proof_mode(proof)=='工艺分层':
                report['制作核验']=verify_layer_proof(proof,profile,report)
                if '执行与视觉核验' in report['制作核验']:
                    report['生图核验状态']=report['制作核验']['执行与视觉核验']
            else:
                report['制作核验']=verify_proof(proof,profile,report)
                report['生图核验状态']=report['制作核验']['执行与视觉核验']
        except Exception as exc:
            report['生图核验状态']={
                '真实执行已验证':False,
                '真实执行验证':'不可验证或未通过：'+str(exc),
                '视觉一致已证明':False,
                '视觉一致性验证':'程序未证明（真实执行核验未通过，暂停对应放行）',
            }
            issue('T4' if '分解图' in profile['生图任务'] else 'T3','、'.join(profile['生图任务'])+' 核验未通过。'+str(exc))
    eng = audit_engineering(proof, report, base, tasks)
    if isinstance(eng, dict):
        report['工程核验结果'] = eng.get('结果')
    return eng


def engineering_template(tasks):
    """T5 / T3 engineering verification template written next to 核验模板.json on route."""
    t5 = next((t for t in (tasks or []) if t.get('编号') == 'T5'), None)
    food_mold = bool(t5 and t5.get('食品制模分流'))
    tpl = {'工程核验': {}}
    if t5:
        if food_mold:
            tpl['工程核验']['食品模具'] = {
                '模具类型': t5['食品制模分流'].get('模具类型') or '',
                '白模验收': {
                    '修复等级': 'L0', '保留原件': True, '已校正实尺与应用缩放': True,
                    '关闭贴图白模对照': True, '当前白模SHA256': '', '用户已确认该版白模': False,
                    '白模确认人': '', '用户确认白模SHA256': '', '关闭材质后具备真实几何起伏': False,
                },
                '倒扣处理': {'已按退出方向核倒扣': True, '存在倒扣': False, '将模具分瓣当作糕点分件': False,
                              '拆分糕点成型': False, '用户同意拆分糕点': False, '选用路线': '', '前序路线排除理由': {}},
                '模具工程': {'保留完整正形': True, '工艺路线': '', '外壁自交': False, '已实测最薄壁厚': False,
                              '最薄壁厚mm': 0, '模壁闭合': False, '进料口畅通': False, '布尔后重验型腔开口与倒扣': False},
                '把数字检查写成实物试模通过': False, '声称可投产': False, '食品接触材料证明已核实': False, '实物试模通过': False,
            }
        else:
            tpl['工程核验']['建模'] = {
                '交付目标': ['可编辑白模'], '约定格式': ['OBJ'], '实际交付类型': ['可编辑白模'],
                '实际交付文件': [], '部件清单': [{'名称': '', '尺寸来源': '实测'}],
                '复开核验': {'单位': 'mm', '独立打开完整': True, '实测部件数': 0, '为真实工程实体': True, '存在真实几何起伏': True},
                '活动件核验': None, '工厂回签': False, '实物试样通过': False, '声称实物合格': False,
                '网格核验': {'OBJ文件': '', '预期包围盒mm': [], '预期部件数': 0, '尺寸容差mm': 0.5,
                              '要求闭合': True, '检查自交': True, '最小壁厚mm': 0.6},
            }
    tpl['工程核验'].setdefault('实尺母版', None)
    tpl['工程核验'].setdefault('专项结构', [])
    tpl['工程核验'].setdefault('矢量化', None)
    tpl['工程核验'].setdefault('CDR复开', None)
    return tpl


def audit_engineering(proof, report, base, tasks=None):
    """P0-3 wiring: run the 9 engineering / catalog / vectorization verifiers from the real
    self-check entry. Reads 工程核验 from the proof record, blocks on failure, requires the
    matching section for T5 routes, and records results into the self-check report."""
    import engineering
    task_ids = {t.get('编号') for t in (tasks or [])}
    has_t5 = 'T5' in task_ids
    t5_task = next((t for t in (tasks or []) if t.get('编号') == 'T5'), None)
    food_mold = bool(t5_task and t5_task.get('食品制模分流'))
    results = {}
    warnings = []
    issues = []

    data = None
    if proof:
        try:
            data = json.loads((Path(proof) / '核验.json').read_text('utf-8-sig'))
        except Exception:
            data = None
    eng = (data or {}).get('工程核验') if data is not None else None

    def fail(why):
        report['阻断项'].append({'项目': '交付核验 · T5', '说明': why, '关联阶段': 'T5'})

    def run_section(key, label, fn):
        rec = eng.get(key)
        if rec is None or rec == {}:
            return
        try:
            res = fn(rec)
            results[label] = res
            if isinstance(res, dict) and res.get('状态') in ('不通过', '退回重生成', '仅参考稿放行', '待核厂方参数', '有冲突', '待确认', '有能力缺口'):
                issues.append(f'{label} 未通过：{res}')
        except ValueError as exc:
            issues.append(f'{label} 未通过：{exc}')
            results[label] = {'状态': '不通过', '问题': [str(exc)]}

    if has_t5:
        if eng is None:
            fail('T5 缺少「工程核验」记录：请把建模/制模核验数据写入核验.json 的「工程核验」并在交付区提供模型文件，未核验不得放行')
        elif food_mold:
            if not isinstance(eng.get('食品模具'), dict):
                fail('T5 食品制模分流缺少「工程核验.食品模具」记录（白模验收、倒扣处理与模具工程），未核验不得放行')
            else:
                run_section('食品模具', '食品模具工程', engineering.verify_food_mold_delivery)
        else:
            if not isinstance(eng.get('建模'), dict):
                fail('T5 缺少「工程核验.建模」记录（交付目标、部件清单、复开核验与网格核验），未核验不得放行')
            else:
                run_section('建模', '三维建模交付', engineering.verify_model_delivery)
                rec = eng['建模']
                mesh_cfg = rec.get('网格核验') or {}
                obj_rel = str(mesh_cfg.get('OBJ文件') or '').strip() or next(
                    (str(f) for f in (rec.get('实际交付文件') or []) if str(f).lower().endswith('.obj')), '')
                if obj_rel:
                    if obj_rel not in (report['文件SHA256'] or {}):
                        issues.append(f'网格核验 OBJ 文件「{obj_rel}」不在交付区中')
                    else:
                        try:
                            mesh = engineering.inspect_obj_mesh(
                                base / obj_rel,
                                expected_bbox_mm=mesh_cfg.get('预期包围盒mm') or None,
                                expected_parts=mesh_cfg.get('预期部件数') or None,
                                tol_mm=float(mesh_cfg.get('尺寸容差mm', 0.5)),
                                require_closed=mesh_cfg.get('要求闭合', False) is True,
                                check_self_intersection=mesh_cfg.get('检查自交', False) is True,
                                min_wall_mm=mesh_cfg.get('最小壁厚mm'),
                            )
                            results['OBJ网格实读'] = mesh
                            if mesh['状态'] != '通过':
                                issues.append(f'OBJ 网格实读未通过：{mesh["问题"]}')
                        except ValueError as exc:
                            issues.append(f'OBJ 网格实读失败：{exc}')
                else:
                    issues.append('工程核验.建模 未指定 OBJ 文件，无法自动核验实尺网格')

    for key, label, fn in (
            ('实尺母版', '实尺母版', engineering.verify_real_scale_master),
            ('矢量化', '矢量化核验', geometry.verify_vectorization_record),
            ('CDR复开', 'CDR复开核验', geometry.audit_cdr_reopen),
    ):
        if eng is not None and isinstance(eng.get(key), dict):
            run_section(key, label, fn)
    if eng is not None and isinstance(eng.get('专项结构'), list):
        for idx, item in enumerate(eng['专项结构'], 1):
            if not isinstance(item, dict):
                issues.append(f'专项结构第 {idx} 项须为对象')
                continue
            kind = str(item.get('品类') or '').strip()
            if kind:
                try:
                    res = engineering.verify_structural_18_3(kind, item.get('参数') or {})
                    results[f'专项结构{idx}_{kind}'] = res
                    if res['状态'] == '不通过':
                        issues.append(f'专项结构「{kind}」未通过：{res["问题"]}')
                except ValueError as exc:
                    issues.append(f'专项结构「{kind}」未通过：{exc}')

    if 'T3' in task_ids and (eng is None or not isinstance(eng.get('矢量化'), dict)):
        warnings.append({'项目': 'T3 缺少矢量化核验记录', '说明': '17-1 未提供「工程核验.矢量化」（源图→描摹对比→隐藏位图验收），请补充或人工复核后重检。'})
    if 'T3' in task_ids and (eng is None or not isinstance(eng.get('CDR复开'), dict)):
        warnings.append({'项目': 'T3 缺少 CDR 复开核验记录', '说明': '05-3 未提供「工程核验.CDR复开」（主稿/兼容稿逐版本复开与 D13 纹样定位），请补充或人工复核后重检。'})

    for why in issues:
        fail(why)
    return {'结果': results, '提醒项': warnings}


LOAD_IMAGE_CLASSES = ('LoadImage', 'LoadImageFromPath', 'LoadImageOutput')
DEAD_END_CLASSES = {
    'SolidMask', 'ConditioningZeroOut', 'GetImageSize', 'ImageSize', 'ImageDimensions',
    'CheckpointLoaderSimple', 'CheckpointLoader', 'UNETLoader', 'VAELoader',
    'CLIPLoader', 'DualCLIPLoader', 'TripleCLIPLoader', 'QuadrupleCLIPLoader',
    'ControlNetLoader', 'DiffControlNetLoader', 'CLIPVisionLoader', 'StyleModelLoader',
    'LoraLoader', 'LoraLoaderModelOnly', 'CLIPTextEncode', 'CLIPTextEncodeSDXL',
    'CLIPTextEncodeFlux', 'LoadImageMask', 'PreviewImage',
}
SKIP_TRACE_INPUTS = {
    'vae', 'clip', 'control_net', 'style_model', 'clip_vision',
    'mask', 'attn_mask', 'noise_mask', 'filename_prefix',
    'seed', 'noise_seed', 'sampler', 'sigmas', 'negative',
    'gligen_textbox_model', 'ipadapter',
}
WEIGHT_INPUT_KEYS = (
    'strength', 'weight', 'image_weight', 'ip_weight',
    'cn_strength', 'control_strength', 'conditioning_scale',
    'scale', 'multiplier',
)
PASSTHROUGH_BASE_KEYS = ('model', 'conditioning', 'positive')
SAMPLER_CLASSES = {'KSampler', 'KSamplerAdvanced', 'SamplerCustom', 'SamplerCustomAdvanced'}
GUIDER_CLASSES = {'CFGGuider', 'BasicGuider', 'PerpNegGuider'}
HEX64_RE = re.compile(r'^[0-9a-f]{64}$')


def _finite_num(val):
    if type(val) in (int, float) and math.isfinite(val):
        return float(val)
    return None


def _parse_link(link):
    if (isinstance(link, list) and len(link) == 2 and type(link[0]) in (str, int)
            and type(link[1]) is int and link[1] >= 0):
        return str(link[0]), link[1]
    return None, None


def _canon_workflow(nodes):
    require(isinstance(nodes, dict) and nodes, '需要非空 ComfyUI API 格式工作流')
    canon = {}
    for k, v in nodes.items():
        key = str(k).strip()
        require(key and isinstance(v, dict) and isinstance(v.get('class_type'), str) and v['class_type'].strip(),
                f'ComfyUI 节点 {k} 结构无效')
        ctype = v['class_type'].strip()
        inputs = v.get('inputs', {})
        require(isinstance(inputs, dict), f'ComfyUI 节点 {key} 的 inputs 须为对象')
        if ctype == 'LoadImageFromPath':
            norm_in = dict(inputs)
            for pk in ('image', 'image_path', 'path'):
                if pk in norm_in and isinstance(norm_in[pk], str) and norm_in[pk].strip():
                    norm_in[pk] = Path(norm_in[pk].replace('\\', '/')).name
            inputs = norm_in
        canon[key] = {'class_type': ctype, 'inputs': inputs}
    return canon


def _split_comfy_annotated(raw_value, default_type='input'):
    require(isinstance(raw_value, str) and raw_value.strip(), 'ComfyUI 加载节点缺少有效文件名')
    text = raw_value.strip().replace('\\', '/')
    folder_type = default_type
    m = re.match(r'^(.*?)\s+\[(input|output|temp)\]$', text)
    if m:
        text, folder_type = m.group(1).strip(), m.group(2)
    pure = Path(text)
    parts = [p for p in text.split('/') if p not in ('', '.')]
    require(parts and '..' not in parts and not pure.is_absolute() and ':' not in parts[0],
            f'ComfyUI 加载节点路径非法或包含越界片段：{raw_value}')
    filename = parts[-1]
    subfolder = '/'.join(parts[:-1])
    return filename, subfolder, folder_type


def _is_single_image_source(nodes, node_id):
    node = nodes.get(node_id)
    if not isinstance(node, dict):
        return False
    ctype = str(node.get('class_type', ''))
    if ctype in LOAD_IMAGE_CLASSES:
        return True
    if ctype == 'EmptyImage':
        bs = _finite_num((node.get('inputs') or {}).get('batch_size', 1))
        return bs == 1.0
    return False


def _node_zero_weight_reason(ctype, inputs):
    for key in WEIGHT_INPUT_KEYS:
        if key in inputs:
            val = _finite_num(inputs[key])
            if val is not None and val <= 0.0:
                return f'{ctype} 参数 {key}={inputs[key]}（零权重或非正权重）'
    if 'weight_style' in inputs or 'weight_composition' in inputs:
        ws = _finite_num(inputs.get('weight_style', 0))
        wc = _finite_num(inputs.get('weight_composition', 0))
        if (ws is not None and ws <= 0.0) and (wc is not None and wc <= 0.0):
            return f'{ctype} 风格与构图权重均为零'
    for sk, ek in (('start_percent', 'end_percent'), ('start_at', 'end_at')):
        if sk in inputs or ek in inputs:
            s = _finite_num(inputs.get(sk, 0.0))
            e = _finite_num(inputs.get(ek, 1.0))
            if s is not None and e is not None and (s >= e or e <= 0.0 or s >= 1.0):
                return f'{ctype} 生效区间 [{s:g}, {e:g}] 为空'
    return None


def _active_upstream_edges(nodes, node_id, out_slot, full_noise, blocked_reasons):
    node = nodes.get(node_id)
    if not isinstance(node, dict):
        return []
    ctype = str(node.get('class_type') or '').strip()
    if not ctype or ctype.startswith('Empty') or ctype in DEAD_END_CLASSES:
        if ctype in ('ConditioningZeroOut', 'LoadImageMask') or ctype.startswith('Empty'):
            blocked_reasons.append(f'节点 {node_id} ({ctype}) 不传递参考图像内容')
        return []
    inputs = node.get('inputs')
    if not isinstance(inputs, dict):
        return []

    if node.get('mode') == 2 or inputs.get('mute') is True:
        blocked_reasons.append(f'节点 {node_id} ({ctype}) 已静音（mute）')
        return []
    if node.get('mode') == 4 or inputs.get('bypass') is True or inputs.get('enabled') is False:
        blocked_reasons.append(f'节点 {node_id} ({ctype}) 处于旁路或禁用状态')
        edges = []
        for k in PASSTHROUGH_BASE_KEYS:
            if k in inputs:
                edges.append((k, inputs[k], full_noise))
        return edges

    if ctype in ('ControlNetApplyAdvanced', 'InpaintModelConditioning') and out_slot == 1:
        blocked_reasons.append(f'节点 {node_id} ({ctype}) 仅使用了负向（negative）输出槽')
        return [('negative', inputs.get('negative'), full_noise)] if 'negative' in inputs else []

    if ctype in ('VAEDecode', 'VAEDecodeTiled'):
        return [('samples', inputs.get('samples'), full_noise)]

    if ctype in ('VAEEncode', 'VAEEncodeTiled'):
        if full_noise:
            blocked_reasons.append(f'节点 {node_id} ({ctype}) 编码的参考图在下游采样器 denoise>=1.0 下被纯噪声完全覆盖')
            return []
        return [('pixels', inputs.get('pixels'), False)]

    if ctype == 'VAEEncodeForInpaint':
        return [('pixels', inputs.get('pixels'), False)]

    if ctype == 'SetLatentNoiseMask':
        return [('samples', inputs.get('samples'), False)]

    if ctype == 'InpaintModelConditioning':
        return [(k, inputs.get(k), False) for k in ('positive', 'pixels') if k in inputs]

    if ctype in SAMPLER_CLASSES or ctype in GUIDER_CLASSES:
        sampler_full_noise = False
        if ctype == 'KSampler':
            d = _finite_num(inputs.get('denoise'))
            if d is not None and d >= 1.0:
                sampler_full_noise = True
        elif ctype == 'KSamplerAdvanced':
            add_noise = inputs.get('add_noise', 'enable')
            start = _finite_num(inputs.get('start_at_step', 0))
            end = _finite_num(inputs.get('end_at_step', 10000))
            steps = _finite_num(inputs.get('steps', 20))
            if add_noise == 'enable' and start is not None and start <= 0 and (end is None or steps is None or end >= steps):
                sampler_full_noise = True
        elif ctype in ('SamplerCustom', 'SamplerCustomAdvanced'):
            sig_parent, _ = _parse_link(inputs.get('sigmas'))
            if sig_parent in nodes and isinstance(nodes.get(sig_parent), dict):
                sd = _finite_num((nodes[sig_parent].get('inputs') or {}).get('denoise'))
                if sd is not None and sd >= 1.0:
                    sampler_full_noise = True
        edges = []
        for k in ('model', 'positive', 'guider', 'conditioning'):
            if k in inputs:
                edges.append((k, inputs[k], False))
        for k in ('latent_image', 'samples', 'latent'):
            if k in inputs:
                edges.append((k, inputs[k], full_noise or sampler_full_noise))
        if 'negative' in inputs and _parse_link(inputs.get('negative'))[0] is not None:
            blocked_reasons.append(f'采样节点 {node_id} ({ctype}) 的 negative 负向条件不计入有效参考图输入')
        return edges

    if ctype == 'ConditioningAverage':
        s = _finite_num(inputs.get('conditioning_to_strength'))
        edges = []
        if s is None or s > 0.0:
            edges.append(('conditioning_to', inputs.get('conditioning_to'), full_noise))
        else:
            blocked_reasons.append(f'节点 {node_id} (ConditioningAverage) conditioning_to_strength=0')
        if s is None or s < 1.0:
            edges.append(('conditioning_from', inputs.get('conditioning_from'), full_noise))
        else:
            blocked_reasons.append(f'节点 {node_id} (ConditioningAverage) conditioning_to_strength=1 屏蔽了 conditioning_from')
        return edges

    if ctype in ('ImageBlend', 'Blend'):
        f = _finite_num(inputs.get('blend_factor'))
        mode = inputs.get('blend_mode', 'normal')
        edges = []
        if f is None or not (f >= 1.0 and mode in (None, '', 'normal')):
            edges.append(('image1', inputs.get('image1'), full_noise))
        else:
            blocked_reasons.append(f'节点 {node_id} ({ctype}) blend_factor=1 覆盖了 image1')
        if f is None or f > 0.0:
            edges.append(('image2', inputs.get('image2'), full_noise))
        else:
            blocked_reasons.append(f'节点 {node_id} ({ctype}) blend_factor=0 屏蔽了 image2')
        return edges

    if ctype == 'LatentBlend':
        f = _finite_num(inputs.get('blend_factor'))
        mode = inputs.get('blend_mode', 'normal')
        edges = []
        if f is None or f > 0.0:
            edges.append(('samples1', inputs.get('samples1'), full_noise))
        else:
            blocked_reasons.append(f'节点 {node_id} (LatentBlend) blend_factor=0 屏蔽了 samples1')
        if f is None or not (f >= 1.0 and mode in (None, '', 'normal')):
            edges.append(('samples2', inputs.get('samples2'), full_noise))
        else:
            blocked_reasons.append(f'节点 {node_id} (LatentBlend) blend_factor=1 屏蔽了 samples2')
        return edges

    if ctype in ('ImageFromBatch', 'LatentFromBatch'):
        key = 'image' if ctype == 'ImageFromBatch' else 'samples'
        b_idx = inputs.get('batch_index')
        b_len = inputs.get('length')
        parent_id, _ = _parse_link(inputs.get(key))
        parent = nodes.get(parent_id) if parent_id in nodes else None
        if (isinstance(parent, dict) and parent.get('class_type') in ('ImageBatch', 'LatentBatch')
                and type(b_idx) is int and type(b_len) is int and b_len >= 1):
            p_in = parent.get('inputs') or {}
            k1, k2 = ('image1', 'image2') if parent['class_type'] == 'ImageBatch' else ('samples1', 'samples2')
            p1, _ = _parse_link(p_in.get(k1))
            if _is_single_image_source(nodes, p1):
                selected_keys = []
                if b_idx == 0:
                    selected_keys.append(k1)
                if b_idx <= 1 < b_idx + b_len:
                    selected_keys.append(k2)
                if len(selected_keys) < 2:
                    blocked_reasons.append(f'节点 {node_id} ({ctype}) 批次切片排除了未选分支')
                return [(sk, p_in.get(sk), full_noise) for sk in selected_keys]
        return [(key, inputs.get(key), full_noise)]

    if any(tok in ctype.lower() for tok in ('switch', 'mux', 'selector')):
        if 'boolean' in inputs and type(inputs['boolean']) is bool:
            allow = {'on_true', 'true', 'if_true', 'input_true', 'a'} if inputs['boolean'] else {'on_false', 'false', 'if_false', 'input_false', 'b'}
            matched = [(k, v, full_noise) for k, v in inputs.items() if k.lower() in allow]
            if matched:
                blocked_reasons.append(f'选择节点 {node_id} ({ctype}) 仅启用了 boolean={inputs["boolean"]} 分支')
                return matched
        if 'select' in inputs and type(inputs['select']) is int:
            sel = inputs['select']
            numbered = [k for k in inputs if re.search(r'\d+$', k)]
            if numbered:
                matched = [(k, inputs[k], full_noise) for k in numbered if int(re.search(r'(\d+)$', k).group(1)) == sel]
                blocked_reasons.append(f'选择节点 {node_id} ({ctype}) 仅启用了 select={sel} 分支')
                return matched

    zw_reason = _node_zero_weight_reason(ctype, inputs)
    if zw_reason:
        blocked_reasons.append(f'节点 {node_id} {zw_reason}')
        if ctype in ('ConditioningSetAreaStrength', 'ConditioningMultiply'):
            return []
        return [(k, inputs[k], full_noise) for k in PASSTHROUGH_BASE_KEYS if k in inputs]

    return [(k, v, full_noise) for k, v in inputs.items() if k not in SKIP_TRACE_INPUTS]


def trace_workflow(nodes, output_node=None):
    """Resolve selected SaveImage and trace active, non-bypassed, non-zero-weight LoadImage nodes."""
    require(isinstance(nodes, dict), '需要 ComfyUI API 格式工作流')
    outputs = {k for k, v in nodes.items() if isinstance(k, str) and k.strip() and isinstance(v, dict)
               and v.get('class_type') == 'SaveImage'}
    require(outputs, 'ComfyUI 缺少 SaveImage 输出节点')
    if output_node is None or output_node == '':
        require(len(outputs) == 1, 'ComfyUI 有多个 SaveImage，请在本次生图记录中填写输出节点 ID')
        selected = next(iter(outputs))
    else:
        require(type(output_node) in (str, int), 'ComfyUI 输出节点 ID 应为字符串或整数')
        selected = str(output_node).strip()
        require(selected in outputs, f'ComfyUI 输出节点 {selected} 不存在或不是 SaveImage')

    inputs = nodes[selected].get('inputs')
    start, start_slot = _parse_link(inputs.get('images')) if isinstance(inputs, dict) else (None, None)
    require(start in nodes and start != selected, f'ComfyUI 输出节点 {selected} 缺少有效的 images 连线')

    stack = [(start, start_slot, False)]
    seen = set()
    active_loads = set()
    blocked_reasons = []
    while stack:
        k, slot, full_noise = stack.pop()
        state = (k, slot, full_noise)
        if state in seen or k in outputs:
            continue
        seen.add(state)
        node = nodes.get(k)
        if not isinstance(node, dict) or not node.get('class_type'):
            continue
        ctype = node.get('class_type')
        if ctype in LOAD_IMAGE_CLASSES:
            if slot == 0:
                active_loads.add(k)
            else:
                blocked_reasons.append(f'加载节点 {k} ({ctype}) 仅连接了非图像输出槽 {slot}')
            continue
        for _, link, next_full_noise in _active_upstream_edges(nodes, k, slot, full_noise, blocked_reasons):
            parent, parent_slot = _parse_link(link)
            if parent in nodes:
                stack.append((parent, parent_slot, next_full_noise))

    if not active_loads:
        detail = ('；检测到旁路或零权重：' + '；'.join(dict.fromkeys(blocked_reasons))) if blocked_reasons else ''
        raise ValueError(f'ComfyUI 输出节点 {selected} 的 images 链缺有效参考图输入，请检查所选分支{detail}')
    return selected, active_loads


def check_workflow(path, output_node=None):
    """Static active-branch reachability for one SaveImage. Does not attest runtime file identity."""
    nodes = json.loads(path.read_text('utf-8-sig'))
    selected, active_loads = trace_workflow(nodes, output_node)
    return {'输出节点': selected, '有效加载节点': sorted(active_loads)}


def _parse_output_index(raw_index, total_images, selected):
    if raw_index is None or raw_index == '':
        require(total_images == 1, f'ComfyUI 输出节点 {selected} 产出了 {total_images} 张图片，请在生图记录中填写输出序号')
        return 0
    if type(raw_index) is int:
        idx = raw_index
    elif isinstance(raw_index, str) and re.fullmatch(r'\d+', raw_index.strip()):
        idx = int(raw_index.strip())
    else:
        raise ValueError('ComfyUI 输出序号应为非负整数')
    require(0 <= idx < total_images, f'ComfyUI 输出节点 {selected} 的输出序号 {idx} 越界（共 {total_images} 张）')
    return idx


def _reachable_load_nodes(nodes, selected):
    outputs = {k for k, v in nodes.items() if isinstance(v, dict) and v.get('class_type') == 'SaveImage'}
    inputs = nodes[selected].get('inputs')
    start, _ = _parse_link(inputs.get('images')) if isinstance(inputs, dict) else (None, None)
    if start not in nodes:
        return set()
    stack = [start]
    seen = set()
    loads = set()
    while stack:
        k = stack.pop()
        if k in seen or k not in nodes or k in outputs:
            continue
        seen.add(k)
        node = nodes[k]
        if not isinstance(node, dict):
            continue
        if node.get('class_type') in LOAD_IMAGE_CLASSES:
            loads.add(k)
        upstream = node.get('inputs')
        if isinstance(upstream, dict):
            for ik, link in upstream.items():
                if ik == 'filename_prefix':
                    continue
                parent, _ = _parse_link(link)
                if parent in nodes:
                    stack.append(parent)
    return loads


def verify_comfy_execution(folder, item, ref_sha, out_sha, source_path=None, ref_name=''):
    """16-1b closed-loop runtime evidence check: bind confirmed reference image SHA-256,
    load-node actual input bytes, prompt_id, execution history, selected SaveImage + index,
    and output file bytes, while separating execution proof from visual consistency."""
    wf_rel = str(item.get('工作流') or '').strip()
    require(wf_rel, 'ComfyUI 缺少工作流文件记录')
    wf = (folder / wf_rel).resolve()
    require(wf.is_file() and wf.is_relative_to(folder), 'ComfyUI 工作流不存在或路径越界')
    wf_nodes = json.loads(wf.read_text('utf-8-sig'))
    canon_wf = _canon_workflow(wf_nodes)
    selected, active_loads = trace_workflow(wf_nodes, item.get('输出节点'))

    rec_rel = str(item.get('运行记录') or '').strip()
    require(rec_rel, 'ComfyUI 缺少运行记录，无法验证真实执行与文件身份，暂停放行')
    rec_path = (folder / rec_rel).resolve()
    require(rec_path.is_file() and rec_path.is_relative_to(folder), 'ComfyUI 运行记录不存在或路径越界')
    raw_hist = json.loads(rec_path.read_text('utf-8-sig'))
    require(isinstance(raw_hist, dict), 'ComfyUI 运行记录格式无效，应为 JSON 对象')

    prompt_id = str(item.get('任务号') or '').strip()
    require(prompt_id and prompt_id in raw_hist and isinstance(raw_hist[prompt_id], dict),
            f'ComfyUI 运行记录未包含任务号 {prompt_id}，请勿混用其他任务记录')
    entry = raw_hist[prompt_id]

    status = entry.get('status')
    require(isinstance(status, dict) and status.get('completed') is True and status.get('status_str') == 'success',
            f'ComfyUI 任务 {prompt_id} 状态未完成或未成功，暂停放行')
    msgs = status.get('messages')
    if isinstance(msgs, list):
        for msg in msgs:
            if isinstance(msg, list) and msg and msg[0] in ('execution_error', 'execution_interrupted'):
                raise ValueError(f'ComfyUI 任务 {prompt_id} 存在错误或中断记录：{msg[0]}')

    prompt_tuple = entry.get('prompt')
    require(isinstance(prompt_tuple, list) and len(prompt_tuple) >= 3
            and str(prompt_tuple[1]) == prompt_id and isinstance(prompt_tuple[2], dict),
            f'ComfyUI 运行记录中的 prompt 元组无效或任务号与 {prompt_id} 不一致')
    if len(prompt_tuple) >= 5 and isinstance(prompt_tuple[4], list):
        require(selected in {str(x) for x in prompt_tuple[4]},
                f'ComfyUI 任务 {prompt_id} 实际执行目标未包含所选输出节点 {selected}')

    executed_nodes = prompt_tuple[2]
    canon_exec = _canon_workflow(executed_nodes)
    require(canon_exec == canon_wf, 'ComfyUI 工作流文件与运行记录中实际执行的节点及参数不一致')

    if source_path is not None and source_path.suffix.lower() == '.png':
        from PIL import Image
        with Image.open(source_path) as im:
            embedded_prompt = im.info.get('prompt')
        if embedded_prompt is not None:
            try:
                parsed_png_prompt = json.loads(embedded_prompt)
            except Exception as exc:
                raise ValueError('ComfyUI 输出 PNG 内嵌 prompt 元数据损坏') from exc
            require(isinstance(parsed_png_prompt, dict) and _canon_workflow(parsed_png_prompt) == canon_exec,
                    'ComfyUI 输出 PNG 内嵌工作流与本次运行记录不一致（疑似换用其他任务图片）')

    recorded_inputs = entry.get('inputs')
    require(isinstance(recorded_inputs, dict) and recorded_inputs,
            'ComfyUI 运行记录缺少加载节点实际输入摘要（inputs），无法实证原图文件身份，暂停放行')

    all_branch_loads = _reachable_load_nodes(executed_nodes, selected) | set(active_loads)
    for lid in sorted(all_branch_loads):
        require(lid in recorded_inputs and isinstance(recorded_inputs[lid], dict),
                f'ComfyUI 运行记录缺少加载节点 {lid} 的实际输入摘要，无法实证文件身份，暂停放行')
        rec_in = recorded_inputs[lid]
        in_sha = rec_in.get('sha256')
        require(isinstance(in_sha, str) and HEX64_RE.fullmatch(in_sha),
                f'ComfyUI 加载节点 {lid} 缺少有效的 64 位小写 SHA-256 输入摘要，暂停放行')
        node_cls = executed_nodes[lid].get('class_type')
        node_in = executed_nodes[lid].get('inputs') or {}
        if node_cls in ('LoadImage', 'LoadImageOutput'):
            default_type = 'output' if node_cls == 'LoadImageOutput' else 'input'
            exp_name, exp_sub, exp_type = _split_comfy_annotated(node_in.get('image'), default_type=default_type)
            rec_img = str(rec_in.get('image') or rec_in.get('filename') or '').strip()
            rec_sub = str(rec_in.get('subfolder') or '').strip().strip('/')
            rec_type = str(rec_in.get('type') or default_type).strip()
            require(rec_img == exp_name and rec_sub == exp_sub and rec_type == exp_type,
                    f'ComfyUI 加载节点 {lid} 运行记录中的文件定位与实际执行参数不符')
        elif node_cls == 'LoadImageFromPath':
            raw_p = str(node_in.get('image') or node_in.get('image_path') or node_in.get('path') or '').strip()
            require(raw_p, f'ComfyUI 加载节点 {lid} (LoadImageFromPath) 缺少路径参数')
            exp_base = Path(raw_p.replace('\\', '/')).name
            rec_img = Path(str(rec_in.get('image') or rec_in.get('filename') or '').replace('\\', '/')).name
            require(rec_img == exp_base, f'ComfyUI 加载节点 {lid} 运行记录文件名与路径参数不符')

    matched_ref_nodes = [lid for lid in sorted(active_loads) if recorded_inputs[lid]['sha256'] == ref_sha]
    if not matched_ref_nodes:
        same_name_fake = any(
            ref_name and str(recorded_inputs[lid].get('image') or recorded_inputs[lid].get('filename') or '') == ref_name
            for lid in active_loads
        )
        if same_name_fake:
            raise ValueError('ComfyUI 有效参考加载节点读取了与原图同名但摘要不同的文件（伪造或旧版同名图），暂停放行')
        raise ValueError('ComfyUI 有效参考加载节点实际读取的文件摘要与已确认原图不符（加载了其他图片），暂停放行')

    recorded_outputs = entry.get('outputs')
    require(isinstance(recorded_outputs, dict) and selected in recorded_outputs and isinstance(recorded_outputs[selected], dict),
            f'ComfyUI 运行记录中所选输出节点 {selected} 无实际输出记录')
    out_images = recorded_outputs[selected].get('images')
    require(isinstance(out_images, list) and len(out_images) > 0,
            f'ComfyUI 运行记录中所选输出节点 {selected} 未产出图片')
    out_idx = _parse_output_index(item.get('输出序号'), len(out_images), selected)
    rec_out = out_images[out_idx]
    require(isinstance(rec_out, dict), f'ComfyUI 输出节点 {selected} 序号 {out_idx} 记录无效')
    out_type = str(rec_out.get('type') or 'output').strip()
    require(out_type == 'output', f'ComfyUI 输出节点 {selected} 序号 {out_idx} 类型为 {out_type}，须为正式保存的 output 文件')
    out_fname = str(rec_out.get('filename') or '').strip()
    require(out_fname and '/' not in out_fname and '\\' not in out_fname and '..' not in out_fname,
            f'ComfyUI 输出节点 {selected} 序号 {out_idx} 文件名非法')
    rec_out_sha = rec_out.get('sha256')
    require(isinstance(rec_out_sha, str) and HEX64_RE.fullmatch(rec_out_sha),
            f'ComfyUI 运行记录缺少输出节点 {selected} 序号 {out_idx} 的文件 SHA-256 摘要，无法实证输出字节，暂停放行')
    if rec_out_sha != out_sha:
        if source_path is not None and source_path.name == out_fname:
            raise ValueError(f'ComfyUI 输出节点 {selected} 序号 {out_idx} 的同名文件字节摘要与运行记录不符（同名换图），暂停放行')
        raise ValueError(f'ComfyUI 输出节点 {selected} 序号 {out_idx} 的实际输出摘要与核验图片不符（疑似错选保存分支、换用其他序号或其他任务输出），暂停放行')
    if 'bytes' in rec_out and source_path is not None:
        require(type(rec_out['bytes']) is int and rec_out['bytes'] == source_path.stat().st_size,
                f'ComfyUI 输出节点 {selected} 序号 {out_idx} 的文件字节数与运行记录不符')

    return {
        '工具': 'ComfyUI',
        '任务号': prompt_id,
        '输出节点': selected,
        '输出序号': out_idx,
        '输出文件名': out_fname,
        '命中参考加载节点': matched_ref_nodes,
        '输入原图SHA256': ref_sha,
        '输出SHA256': out_sha,
        '真实执行已验证': True,
        '真实执行验证': '已验证（工作流、运行历史、有效加载节点输入摘要、保存节点输出序号及输出字节闭环一致）',
        '视觉一致已证明': False,
        '视觉一致性验证': '程序未证明（运行证据不证明款数、件数、轮廓、纹样、文案或装配一致，须依复核人逐件对图与人工目测确认）',
    }


def _assert_loopback_server(server_url):
    parsed = urllib.parse.urlparse(server_url)
    require(parsed.scheme in ('http', 'https') and parsed.hostname, 'ComfyUI 服务地址格式无效')
    host = parsed.hostname.lower()
    if host != 'localhost':
        try:
            require(ipaddress.ip_address(host).is_loopback, '仅允许连接本机回环 ComfyUI 服务（127.0.0.1 / localhost / ::1），禁止外发')
        except ValueError as exc:
            raise ValueError('仅允许连接本机回环 ComfyUI 服务（127.0.0.1 / localhost / ::1），禁止外发') from exc
    return server_url.rstrip('/')


def build_comfy_record(history_data, prompt_id, comfy_root=None, server_url=None):
    """Build a desensitized 16-1b ComfyUI execution record binding actual input and output file SHA-256 digests."""
    pid = str(prompt_id or '').strip()
    require(pid, '导出 ComfyUI 运行记录须指定任务号 prompt_id')
    opener = None
    base_url = None
    if server_url:
        base_url = _assert_loopback_server(server_url)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if history_data is None:
        require(opener is not None, '须提供原始 history JSON 文件或本机 --server 地址')
        with opener.open(f'{base_url}/history/{urllib.parse.quote(pid, safe="")}', timeout=10.0) as resp:
            history_data = json.loads(resp.read().decode('utf-8'))
    require(isinstance(history_data, dict) and pid in history_data and isinstance(history_data[pid], dict),
            f'原始历史记录中未找到任务号 {pid}')

    raw_entry = history_data[pid]
    prompt_tuple = raw_entry.get('prompt')
    require(isinstance(prompt_tuple, list) and len(prompt_tuple) >= 3
            and str(prompt_tuple[1]) == pid and isinstance(prompt_tuple[2], dict),
            f'任务 {pid} 的 prompt 记录不完整或任务号不匹配')
    executed_nodes = _canon_workflow(prompt_tuple[2])

    root_dir = Path(comfy_root).resolve() if comfy_root else None

    def read_media_bytes(filename, subfolder, folder_type):
        require(folder_type in ('input', 'output', 'temp'), f'不支持的 ComfyUI 目录类型：{folder_type}')
        clean_name, clean_sub, _ = _split_comfy_annotated(f'{subfolder}/{filename}' if subfolder else filename, default_type=folder_type)
        if root_dir is not None:
            type_root = (root_dir / folder_type).resolve()
            target = (type_root / clean_sub / clean_name).resolve() if clean_sub else (type_root / clean_name).resolve()
            require(target.is_file() and target.is_relative_to(type_root),
                    f'ComfyUI {folder_type} 目录中未找到文件或路径越界：{clean_sub + "/" if clean_sub else ""}{clean_name}')
            return target.read_bytes()
        if opener is not None:
            qs = urllib.parse.urlencode({'filename': clean_name, 'subfolder': clean_sub, 'type': folder_type})
            with opener.open(f'{base_url}/view?{qs}', timeout=15.0) as resp:
                return resp.read()
        raise ValueError('生成运行记录须通过 --comfy-root 或本机 --server 读取实际输入输出字节以计算 SHA-256')

    inputs_meta = {}
    for nid, node in sorted(executed_nodes.items()):
        ctype = node['class_type']
        n_in = node['inputs']
        if ctype in ('LoadImage', 'LoadImageOutput'):
            default_type = 'output' if ctype == 'LoadImageOutput' else 'input'
            fname, sub, ftype = _split_comfy_annotated(n_in.get('image'), default_type=default_type)
            raw_bytes = read_media_bytes(fname, sub, ftype)
            inputs_meta[nid] = {
                'image': fname,
                'subfolder': sub,
                'type': ftype,
                'sha256': hashlib.sha256(raw_bytes).hexdigest(),
                'bytes': len(raw_bytes),
            }
        elif ctype == 'LoadImageFromPath':
            raw_p = str(n_in.get('image') or n_in.get('image_path') or n_in.get('path') or '').strip()
            require(raw_p, f'节点 {nid} (LoadImageFromPath) 缺少文件路径')
            p_obj = Path(raw_p).resolve()
            require(p_obj.is_file(), f'节点 {nid} (LoadImageFromPath) 指向的文件不存在，无法实证摘要')
            raw_bytes = p_obj.read_bytes()
            inputs_meta[nid] = {
                'image': p_obj.name,
                'subfolder': '',
                'type': 'path',
                'sha256': hashlib.sha256(raw_bytes).hexdigest(),
                'bytes': len(raw_bytes),
            }

    raw_outputs = raw_entry.get('outputs')
    require(isinstance(raw_outputs, dict) and raw_outputs, f'任务 {pid} 缺少 outputs 输出记录')
    clean_outputs = {}
    for nid, n_out in sorted(raw_outputs.items(), key=lambda kv: str(kv[0])):
        if not isinstance(n_out, dict) or 'images' not in n_out:
            continue
        imgs = n_out.get('images')
        require(isinstance(imgs, list), f'输出节点 {nid} 的 images 字段无效')
        out_list = []
        for item in imgs:
            require(isinstance(item, dict), f'输出节点 {nid} 的图片项结构无效')
            fname = str(item.get('filename') or '').strip()
            sub = str(item.get('subfolder') or '').strip().replace('\\', '/').strip('/')
            ftype = str(item.get('type') or 'output').strip()
            if ftype == 'output':
                raw_bytes = read_media_bytes(fname, sub, ftype)
                out_list.append({
                    'filename': fname,
                    'subfolder': sub,
                    'type': ftype,
                    'sha256': hashlib.sha256(raw_bytes).hexdigest(),
                    'bytes': len(raw_bytes),
                })
            else:
                out_list.append({'filename': fname, 'subfolder': sub, 'type': ftype})
        clean_outputs[str(nid)] = {'images': out_list}

    raw_extra = prompt_tuple[3] if len(prompt_tuple) > 3 and isinstance(prompt_tuple[3], dict) else {}
    clean_extra = {'create_time': raw_extra['create_time']} if type(raw_extra.get('create_time')) is int else {}
    exec_targets = [str(x) for x in prompt_tuple[4]] if len(prompt_tuple) > 4 and isinstance(prompt_tuple[4], list) else sorted(clean_outputs)

    raw_status = raw_entry.get('status') if isinstance(raw_entry.get('status'), dict) else {}
    clean_msgs = []
    for m in raw_status.get('messages') or []:
        if isinstance(m, list) and len(m) >= 2 and isinstance(m[0], str):
            meta = m[1] if isinstance(m[1], dict) else {}
            safe_meta = {k: meta[k] for k in ('prompt_id', 'node', 'timestamp') if k in meta}
            clean_msgs.append([m[0], safe_meta])

    clean_prompt_nodes = {}
    for nid, node in executed_nodes.items():
        if node['class_type'] == 'LoadImageFromPath':
            redacted_in = dict(node['inputs'])
            for pk in ('image', 'image_path', 'path'):
                if pk in redacted_in and isinstance(redacted_in[pk], str):
                    redacted_in[pk] = Path(redacted_in[pk].replace('\\', '/')).name
            clean_prompt_nodes[nid] = {'class_type': node['class_type'], 'inputs': redacted_in}
        else:
            clean_prompt_nodes[nid] = node

    return {
        pid: {
            'prompt': [prompt_tuple[0], pid, clean_prompt_nodes, clean_extra, exec_targets],
            'inputs': inputs_meta,
            'outputs': clean_outputs,
            'status': {
                'status_str': raw_status.get('status_str', ''),
                'completed': bool(raw_status.get('completed')),
                'messages': clean_msgs,
            },
        }
    }


def split_script(record,out):
    """Generate a fixed Photoshop script with validated numeric regions and quoted labels."""
    from PIL import Image
    data=json.loads(record.read_text('utf-8-sig'))
    job=data['生图']['分解图']
    folder=record.resolve().parent
    source=(folder/job['图片']).resolve()
    ref=(folder/data['原图']).resolve()
    require(out.suffix.lower()=='.jsx' and source.is_relative_to(folder) and ref.is_relative_to(folder),'请指定核验目录内的图片和新的 .jsx 输出')
    require(source.suffix.lower() in ('.jpg','.jpeg','.png','.tif','.tiff'),'分解图请用 PNG、JPG 或 TIFF')
    ref_sha,src_sha=sha(ref),sha(source)
    require(job['输出SHA256']==src_sha and job['输入原图SHA256']==ref_sha and ref_sha!=src_sha,'必须先完成原图引导的分解图并核对摘要')
    require(job['任务号'].strip() and job['工具'].strip() and job['完成时间'].strip(),'缺生图任务信息')
    lock_info=verify_input_lock(data,need_split=True,need_die=False)
    completed_dt=_parse_tz_time(job['完成时间'],'分解图完成时间')
    verify_job_capability_and_consistency('分解图',job,lock_info,src_sha,completed_dt)
    if 'comfy' in job['工具'].lower():
        verify_comfy_execution(folder,job,ref_sha,src_sha,source_path=source,ref_name=ref.name)
    with Image.open(source) as im:
        w,h=im.size
    regions=[]
    valid_ids=set(lock_info['零件索引'])|set(lock_info['画面索引'])
    mapped_parts=set()
    for row in data['PS']['图层映射']:
        name=row['图层'].strip()
        l,t,r,b=row['区域px']
        require(name and len(name)<120 and not REF_LAYER_RE.search(name) and all(type(v) is int for v in (l,t,r,b)) and 0<=l<r<=w and 0<=t<b<=h,'图层名称或分件像素范围有误')
        ref_id=str(row.get('清单编号') or '').strip()
        require(ref_id in valid_ids,f'16-2 分件框「{name}」缺少有效清单编号（须关联锁定零件或 D13 画面编号）')
        if ref_id in lock_info['零件索引']:
            mapped_parts.add(ref_id)
        for key,x,y,u,v in regions:
            require(key!=name and (r<=x or l>=u or b<=y or t>=v),'分件框重叠或图层重名 '+name)
        regions.append([name,l,t,r,b])
    require(len(regions)>=2,'至少两个独立分件框')
    missing_parts=sorted(set(lock_info['零件索引'])-mapped_parts)
    require(not missing_parts,f'03-1 / 16-2 分件框遗漏锁定零件清单项：{missing_parts}')
    body=Path(__file__).with_name('split.jsx.in').read_text('utf8')
    with out.open('x',encoding='utf8') as file:
        file.write(body.replace('/*INPUT*/',json.dumps([source.as_posix(),regions,w,h],ensure_ascii=True)))

"""Extract candidates only. The host agent reconciles meanings and sources."""
import re,unicodedata
from decimal import Decimal
FIELDS='产品 主题 受众 场景 尺寸 材质 工艺 包装 数量 单件成本 零售价 总预算 交期 交付格式'.split()
PHRASES={
'产品':'金属冰箱贴 亚克力冰箱贴 木制冰箱贴 冰箱贴 亚克力钥匙扣 钥匙扣 徽章 胸针 书签 镂空本 笔记本 纸雕明信片 九宫格胶片明信片 胶片明信片 明信片 帆布袋 托特包 无纺布袋 手提袋 卡套 折扇 丝巾 晴雨伞 毛绒玩具 竹木拼图 拼图 保温杯 马克杯 盲盒',
'材质':'锌合金 亚克力 黄铜 不锈钢 金属 榉木 木质 竹材 纸板 卡纸 铜版纸 白卡纸 棉布 帆布 无纺布 硅胶 树脂 陶瓷',
'工艺':'烫金 烫银 丝印 丝网印刷 UV印刷 UV 彩印 激光雕刻 激光切割 雕刻 镂空 烤漆 滴胶 电镀 压凹 压凸 刺绣',
'包装':'悬浮盒 背卡 纸盒 礼盒 纸套 自封袋 独立包装 吸塑盒',
'交付格式':'CDR PSD PDF SVG PNG JPG OBJ STL AI PPTX',
'风格':'新中式 国潮 水墨 工笔 扁平 几何 极简 复古 写实 卡通 可爱 Q版 手绘 木刻 版画 剪纸 拼贴 浮雕 线描 留白 低饱和 高饱和',
'受众':'亲子家庭 小学生 中学生 大学生 年轻人 游客 儿童 商务人士 收藏者'}
NEG=r'不要|不做|不能用|不能有|不能|不含|避免|禁止|拒绝|不采用|不用|不需要|去掉|不要用|无须|排除|别用'
U=r'(?:毫米|厘米|mm|cm|米|m)'
N=r'(?:\d+(?:\.\d+)?)'
DIMS=re.compile(fr'({N})\s*({U})?\s*[x×*乘]\s*({N})\s*({U})?(?:\s*[x×*乘]\s*({N})\s*({U})?)?',re.I)
def as_mm(x,u):
    n=Decimal(x)*{'mm':1,'毫米':1,'cm':10,'厘米':10,'米':1000,'m':1000}[u.lower()]
    return int(n) if n==int(n) else float(n)
def draft(text):
    if not text.strip():raise ValueError('需求原文为空')
    d={'版本':'0.3','项目':'未命名文创','原文':text,'参数':{k:{'值':'','状态':'待确认','依据':''} for k in FIELDS},
       '线索':[],'问题':[],'来源':[{'编号':'S1','定位':'本次需求原文','类型':'用户描述','摘录':text}],
       '元素':[],'风格':{'方向':'','色板':[],'线条':'','构图':'','字体':'','保留':[],'禁用':[]},
       '方案数':3,'方案':[],'建议':{'编号':'','理由':''}}
    for original in re.split(r'[，,。；;！!？?\n]+',text):
        s=unicodedata.normalize('NFKC',original).strip()
        if not s:continue
        def add(field,val,kind='候选'):
            d['线索'].append({'字段':field,'值':val,'说明':kind,'原句':original.strip()})
        parts=re.split(r'(?:改成|改为|但是|而是|替换为|换成|只要|只用|保留|但要)',s)
        for part in parts:
            for k,words in PHRASES.items():
                pats=[r'(?<![A-Za-z])'+re.escape(w)+r'(?![A-Za-z])' if w.isascii() else re.escape(w) for w in sorted(words.split(),key=len,reverse=True)]
                for match in re.finditer('|'.join(pats),part,re.I):
                    val=match[0]
                    if k=='交付格式' and val.upper()=='AI' and re.search('AI生成|AI绘图|AI出图',part,re.I):continue
                    if re.search(NEG,part[:match.start()]):
                        add(k,val,'否定线索')
                        if val not in d['风格']['禁用']:d['风格']['禁用'].append(val)
                    else:add(k,val)
        for m in DIMS.finditer(s):
            seq=[(m[i],m[i+1]) for i in (1,3,5) if m[i]]
            vals=[as_mm(x,u or seq[-1][1]) for x,u in seq] if seq[-1][1] else []
            if re.search('盒|包装|背卡|纸套',s):field='包装尺寸'
            elif re.search('展开',s):field='展开尺寸'
            elif re.search('外廓|外形',s):field='外廓尺寸'
            else:field='尺寸'
            kind='单位待确认' if not vals else ('范围或约数' if re.search('约|不超|以内|左右|至少|最大|最小|以下|以上',s) else '候选')
            d['线索'].append({'字段':field,'值':vals or m[0],'原始值':m[0],'毫米值':vals or None,'说明':kind,'原句':original.strip()})
        for m in re.finditer(fr'(?:有效)?(?:量程|刻度)\s*[:为约]?\s*(?:0\s*[-—–~至到]\s*)?({N})\s*({U})',s,re.I):
            mm_v=as_mm(m[1],m[2])
            d['线索'].append({'字段':'有效量程','值':mm_v,'原始值':m[0],'毫米值':mm_v,'说明':'量程口径，须与外廓尺寸区分核对','原句':original.strip()})
        if re.search(r'(?:展示图|照片|效果图中?|图里|画面中).*?(?:印章|道具|摆件|配件|底座|支架)',s):
            add('展示图附件道具',s,'展示图出现道具/附件，须确认是否随附，不得擅自增列产品')
        for m in re.finditer(r'(?:改为|改成|替换为|换成)\s*([^，,。；;！!？?\n]{1,20})',s):
            add('变更指令',m[1].strip(),'显式变更限定')
        for m in re.finditer(fr'(直径|宽度?|高度?|厚度?|长度?|孔径|出血|线宽|邊距|边距)\s*[:为约]?\s*({N})\s*({U})',s,re.I):
            add(m[1]+'mm',as_mm(m[2],m[3]),'局部尺寸，核对对象')
        for m in re.finditer(fr'({N})\s*(万个|万件|万套|万份|个|件|套|份|枚|本|张|把|只|条|款)',s):
            add('数量' if m[2]!='款' else '款数',m[0],'核对数量口径')
        for m in re.finditer(fr'({N})\s*(万元|元|块钱|块)',s):
            keys=list(re.finditer('成本|出厂价|单价|零售价|售价|定价|总预算|预算',s[:m.start()]))
            field={'成本':'单件成本','出厂价':'出厂价','售价':'零售价','定价':'零售价','零售价':'零售价','总预算':'总预算'}.get(keys[-1][0] if keys else '','金额口径待确认')
            add(field,m[0],'保留原句中的上下限、税费和单位')
        for m in re.finditer(r'(?:主题(?:是|为|:)|以)(.{1,32}?)(?:为主题|为灵感|为核心|为原型|$)',s):
            if not m[0].startswith('以') or '为' in m[0]:add('主题',m[1])
        for m in re.finditer(r'(?:出|给|做|提供|生成|要)([一二两三四五六七八九十\d]+)(?:套|个|种|组|版)(?:设计|创意)?(?:方向|方案)',s):
            n=m[1]
            if n.isdecimal():d['方案数']=int(n)
            elif n in '一二两三四五六七八九十' and len(n)==1:d['方案数']='零一二三四五六七八九十'.index(n.replace('两','二'))
    for k in ('产品','尺寸','包装尺寸','单件成本','零售价','总预算'):
        vals=[i['值'] for i in d['线索'] if i['字段']==k and i['说明']!='否定线索']
        if len(set(map(str,vals)))>1:d['问题'].append(k+'有多个值，请区分版本、对象或备选项。')
    if any(i['说明']=='单位待确认' for i in d['线索']):d['问题'].append('未标单位的尺寸用毫米还是厘米？')
    if any(i['字段']=='金额口径待确认' for i in d['线索']):d['问题'].append('金额指单件成本、零售价还是总预算？')
    if any(i['字段']=='展示图附件道具' for i in d['线索']):d['问题'].append('展示图中出现的实物道具/附件是否随附制作，请明确确认（不得凭图自动增列）。')
    spans=[i['毫米值'] for i in d['线索'] if i['字段']=='有效量程' and i.get('毫米值')]
    outers=[max(i['毫米值']) for i in d['线索'] if i['字段'] in ('尺寸','外廓尺寸') and isinstance(i.get('毫米值'),list) and i['毫米值']]
    if spans and outers and max(spans)>=min(outers):
        d['问题'].append(f'有效量程（{max(spans):g} mm）与产品外廓尺寸（{min(outers):g} mm）存在冲突，请先核定外廓、量程与刻度。')
    return d


IMPACT_MAP = {
    '产品': ['STEP-05', 'T1', 'T2', 'T3', 'T4', 'T5', 'T6'],
    '尺寸': ['T2', 'T3', 'T4', 'T5', '刀版图', 'PS'],
    '形状': ['T3', 'T4', '刀版图'],
    '材质': ['T3', 'T4', 'T5', '成本'],
    '工艺': ['T2', 'T3', 'T4', 'PS', '刀版图'],
    '包装': ['T6', '包装刀版'],
    '交付格式': ['STEP-06-GATE', 'T2', 'T3', 'T7'],
    '主题': ['STEP-04', 'T1', '分解图', 'D13'],
    '出血': ['T2', 'T3', '印刷PDF'],
}


def diff_requirements(old_doc, new_doc):
    """11-2: compute parameter diffs and impacted downstream tasks on requirement change."""
    old_p = (old_doc or {}).get('参数') or {}
    new_p = (new_doc or {}).get('参数') or {}
    changes = []
    impacted = []
    for k in sorted(set(old_p) | set(new_p)):
        ov = (old_p.get(k) or {}).get('值', '')
        nv = (new_p.get(k) or {}).get('值', '')
        os_ = (old_p.get(k) or {}).get('状态', '')
        ns_ = (new_p.get(k) or {}).get('状态', '')
        if ov != nv or os_ != ns_:
            changes.append({'参数': k, '原值': ov, '新值': nv, '原状态': os_, '新状态': ns_})
            for t in IMPACT_MAP.get(k, ['T7']):
                if t not in impacted:
                    impacted.append(t)
    return {'有变更': bool(changes), '变更明细': changes, '受影响环节': impacted}


def audit_requirement_confirmation(doc, visual_props=None):
    """11-2: ensure shown props are not auto-added without user confirmation and size/span conflicts remain explicit."""
    issues = []
    params = (doc or {}).get('参数') or {}
    raw = str((doc or {}).get('原文') or '')
    prod_val = str((params.get('产品') or {}).get('值') or '')
    for prop in (visual_props or []):
        if prop in prod_val and prop not in raw:
            issues.append(f'11-2 不得在用户未明确要求时将展示图道具「{prop}」自动写入产品交付范围')
    size_entry = params.get('尺寸') or {}
    span_entry = params.get('有效量程') or {}
    if isinstance(size_entry.get('值'), list) and size_entry['值'] and span_entry.get('值'):
        m = re.search(r'(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)', str(span_entry['值']), re.I)
        if m:
            span_mm = as_mm(m[1], m[2])
            if span_mm >= max(size_entry['值']) and size_entry.get('状态') != '有冲突' and span_entry.get('状态') != '有冲突':
                issues.append(f'11-2 有效量程（{span_mm:g} mm）与外廓尺寸（{size_entry["值"]}）冲突，必须标为「有冲突」而非静默合并')
    return {'状态': '不通过' if issues else '通过', '问题': issues}


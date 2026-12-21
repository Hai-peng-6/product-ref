"""Project scope derived from two versioned, local OOXML sources. No Office automation."""
from pathlib import Path
import re, json, hashlib, math
from xml.etree import ElementTree as ET
from zipfile import ZipFile
LIB=Path(__file__).resolve().parents[1]/'assets'/'设计资源库'
IGNORED_META={'README.md','.gitkeep'}
FILES={
'设计规范-26-09-07-设计文件注意事项.docx':'4ce73286822fda1010ee53f9c0a1a2be14500cb2e24a695721c731e54e4c0139',
'文创工程文件交付示意图1211.pptx':'bfbd1643075c4fdd1c15bdef17cba413fc9049c0f35e147c468070e817b394fe'}
_OPEN_SOURCE_SECTIONS={
1:'印刷通用规范',2:'CMYK 与 K100 单黑要求',4:'文字转曲要求',5:'工艺矢量要求',6:'半透明转位图要求',7:'条码规范',
9:'文件格式',10:'设计图与分层源文件要求',11:'CDR 版本与 PDF 交付要求',
13:'包装规范',14:'悬浮盒开窗边距要求',15:'挂钩盒结构尺寸要求',17:'悬浮盒超尺背板要求',
21:'建筑设计要求',22:'真实建筑实景对照要求',24:'牌匾题字核对要求',
26:'镂空本',27:'镂空本尺寸与层数基准',29:'封1至封4开窗规范',32:'封面轮廓与出血要求',34:'内芯正反面镜像与正向文字要求',
36:'镂空最窄连接宽度要求',38:'边缘支撑连接宽度要求',40:'单叶与枝干连接宽度要求',42:'逐层雕刻刀线要求',44:'跨层套准与去重要求',
48:'烫金版等',49:'特种工艺矢量与线宽要求',50:'最细线宽大于 0.2 mm 要求',51:'按色拆版要求',53:'重叠下层挖空要求',
59:'胶片明信片',60:'九宫格刀线间隔与胶片粘接边距',
62:'纸雕明信片',63:'纸雕明信片尺寸、刀线与卡头要求',
65:'手提袋',66:'手提袋侧面与粘口尺寸规范',68:'手提袋打孔穿绳位置要求',
69:'帆布袋',70:'帆布袋袋口缝线避让要求',
72:'无纺布袋',73:'无纺布袋丝印色数限制',75:'无纺布袋淋膜胶印选色',76:'无纺布袋分色与线宽间隔要求',
78:'杯类',79:'杯身展开接缝避让要求',
81:'卡套',82:'卡套 PDF 与出血要求',83:'卡套配件图示要求',
}
_OPEN_SOURCE_PS=[_OPEN_SOURCE_SECTIONS.get(i,f'通用工程规范条目 {i}') for i in range(84)]
_OPEN_SOURCE_PAGES={
1:{'标题':'通用出血说明（开源内置基准）','图片数':0},
2:{'标题':'四边 3 mm 出血与安全区（开源内置基准）','图片数':0},
3:{'标题':'出血指示线规范（开源内置基准）','图片数':0},
4:{'标题':'图案延展与居中核对（开源内置基准）','图片数':0},
5:{'标题':'高精度白模说明（开源内置基准）','图片数':0},
6:{'标题':'金属冰箱贴工程交付示意（开源内置基准）','图片数':0},
7:{'标题':'亚克力冰箱贴工程交付示意（开源内置基准）','图片数':0},
8:{'标题':'亚克力钥匙扣正面示意（开源内置基准）','图片数':0},
9:{'标题':'亚克力钥匙扣装配示意（开源内置基准）','图片数':0},
10:{'标题':'毛绒文创三视图示意（开源内置基准）','图片数':0},
11:{'标题':'毛绒文创细节与五金示意（开源内置基准）','图片数':0},
12:{'标题':'木制冰箱贴分层示意（开源内置基准）','图片数':0},
13:{'标题':'商务配饰工程交付示意（开源内置基准）','图片数':0},
14:{'标题':'木制冰箱贴包装展开示意（开源内置基准）','图片数':0},
15:{'标题':'雨伞伞面与配件示意（开源内置基准）','图片数':0},
16:{'标题':'折扇扇面刀模示意（开源内置基准）','图片数':0},
17:{'标题':'丝巾印花展开示意（开源内置基准）','图片数':0},
18:{'标题':'竹木拼图组合效果示意（开源内置基准）','图片数':0},
19:{'标题':'竹木拼图逐件分解示意（开源内置基准）','图片数':0},
}
def library(folder=LIB):
    folder=Path(folder)
    extra=[]
    present=[name for name in FILES if (folder/name).exists()]
    if not present and folder.resolve()==LIB.resolve():
        for p in folder.iterdir():
            if p.name not in FILES and p.name not in IGNORED_META and not p.name.startswith('~$'):extra.append(p.name)
        return list(_OPEN_SOURCE_PS),{k:dict(v) for k,v in _OPEN_SOURCE_PAGES.items()},extra
    for name,h in FILES.items():
        f=folder/name
        if not f.is_file() or f.is_symlink():raise ValueError('缺少原件，请恢复 '+name)
        if hashlib.sha256(f.read_bytes()).hexdigest()!=h:raise ValueError('资源版本已变化，先复核规则索引再比对：'+name)
    for p in folder.iterdir():
        if p.name not in FILES and p.name not in IGNORED_META and not p.name.startswith('~$'):extra.append(p.name)
    with ZipFile(folder/next(iter(FILES))) as z:
        ps=[''.join(t.text or '' for t in p.findall('.//{*}t')).strip() for p in ET.fromstring(z.read('word/document.xml')).findall('.//{*}p')]
    with ZipFile(folder/list(FILES)[1]) as z:
        pages={}
        slide_entries=[]
        for name in z.namelist():
            m=re.fullmatch(r'ppt/slides/slide(\d+)\.xml',name)
            if m:slide_entries.append((int(m[1]),name))
        for i,name in sorted(slide_entries):
            s=ET.fromstring(z.read(name))
            pages[i]=dict(标题=''.join(t.text or '' for t in s.findall('.//{*}t')),图片数=len(s.findall('.//{*}pic')))
    return ps,pages,extra
def mm(v):
    m=re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)\s*',str(v),re.I)
    if m:return float(m[1])*(10 if m[2].lower() in ['cm','厘米'] else 1)
def positive(v):
    return ' '.join(re.split(r'不要|取消|无需|无须|不做|不含|避免|不用|禁止|不需要|不采用|不使用|无包装',x)[0] for x in re.split(r'[，,、；;。/]|改为|改用|但要|只要',str(v)))
def compare(d,plan=None,db=None,custom_index=None):
    ps,pages,extra=db or library()
    params=d.get('参数',{})
    def val(k):
        v=params.get(k,{})
        return v.get('值','') if v.get('状态') not in ('有冲突','不适用') else ''
    rows=[];checks=[];hits=[]
    def add(kind,part,rule,src):
        row={'类别':kind,'制作部分':part,'规范或动作':rule,'依据':src}
        if row not in rows:rows.append(row)
    def word(part,rule,section,*refs,kind='规范'):
        src='Word · '+ps[section].rstrip('：')
        add(kind,part,rule,src)
        for i in refs:
            entry={'位置':src,'段落索引':i,'原文':ps[i]}
            if entry not in hits:hits.append(entry)
    def slide(part,rule,*ids,kind='案例参考'):
        src='PPT 第'+'、'.join(map(str,ids))+'页'
        add(kind,part,rule,src)
        for i in ids:
            entry={'位置':f'PPT 第{i}页',**pages[i]}
            if entry not in hits:hits.append(entry)
    def alert(k,msg,src,level='待确认'):
        checks.append(dict(项目=k,结果=level,说明=msg,依据=src))
    product=positive(val('产品'))
    size=val('尺寸')
    if not(isinstance(size,list) and len(size)>=2 and all(type(x) in (float,int) and math.isfinite(x) and x>0 for x in size)):size=None
    spec=positive(val('材质'))+' '+product
    pack=positive(val('包装'))+' '+product
    process=positive(val('工艺'))+' '+positive((plan or {}).get('工艺',''))
    fmt=positive(val('交付格式')).upper()
    extra_fields=' '.join(positive(val(k)) for k in ['配件','印刷内容','附加要求','结构','图案','元素','建模','条码','建筑'])
    selected=(plan or {}).get('元素',[])
    elements=' '.join(str(e['名称']) for e in d.get('元素',[]) if e.get('编号') in selected)
    unindexed_extra=list(extra)
    if extra:
        indexed_files={item.get('文件名'):item for item in (custom_index or {}).get('原件',[]) if isinstance(item,dict)}
        unindexed_extra=[name for name in extra if name not in indexed_files]
        pending_review=[f"{indexed_files[name].get('编号','未编号')} {name}" for name in extra if name in indexed_files and indexed_files[name].get('状态')!='已索引']
        if unindexed_extra:alert('未索引资源','以下新增内容未纳入比对：'+'、'.join(unindexed_extra),'资源库')
        if pending_review:alert('新增资源待复核','以下新增原件已分配编号但尚未完成读图与规则复核：'+'、'.join(pending_review),'外部索引')
    for k,v in params.items():
        if v.get('状态')=='有冲突':alert(k,str(v.get('值',''))+'，需先核对依据。','项目参数','冲突')
    if not product:
        alert('产品','请先确定产品类型。初筛候选不自动视为已选产品。','项目参数')
    if val('交付格式'):add('项目指定' if params['交付格式'].get('状态')=='用户明确' else '按条件','交付文件',str(val('交付格式')),'项目参数 · 交付格式')
    if plan:
        add('方案建议','画面与结构',plan['构图'],'方案 '+plan['编号'])
        add('方案建议','加工与验证',plan['工艺']+' '+plan['验证'],'方案 '+plan['编号'])
    word('设计图和分层源文件','一并发送。印刷源文件可用 CDR 或 PDF，插画提供 PS 源文件。CDR 默认 20 版，直发工厂用最低版本或 PDF。',9,10,11)
    if re.search(r'\bAI\b',fmt) and not re.search('PDF|CDR',fmt):
        alert('印刷格式','若为印刷交付，原规范不建议仅交 AI，请确认分层 CDR 或 PDF。','Word · 文件格式')
    if not size and val('尺寸') and params.get('尺寸',{}).get('状态')!='有冲突':
        alert('尺寸口径','未提供明确毫米数组，保留原值并人工核对成品、包装和局部尺寸。','项目参数')
    if '建模' in product and not val('印刷')=='是':
        alert('印刷范围','仅制作白模时不需要印刷版，确认是否另含包装或印刷件。','项目参数')
    printed=bool(re.search('本子|笔记本|镂空本|卡套|明信片|背卡|包装盒|折扇|书签|印刷品|纸袋',product) or re.search('印刷|彩印|四色|胶印',process))
    if val('印刷') in ('否','不印刷','无'):printed=False
    if val('印刷')=='是':printed=True
    print_kind='规范' if printed else '按条件'
    word('印刷图层','印刷时矢量和位图用 CMYK。黑色仅 K100，其余三色为 0。文字转曲，工艺图案用矢量，半透明图案转位图。',1,2,4,5,6,kind=print_kind)
    small='折扇' in product and ('单面小' in product or '单面小' in extra_fields)
    bleed=mm(val('出血'))
    if printed and not small and '折扇' not in product:
        slide('出血与安全区','常规印刷四边各延伸 3 mm，重要图文建议向内约 6 mm。出血指示线优先红色，独立置顶，不编组、不印刷。图案须连续延伸，核对居中和对称。',1,2,3,4,kind='通用基准')
        if bleed is not None and abs(bleed-3)>.001:
            alert('出血',f'项目每边 {bleed:g} mm，与通用 3 mm 不同，按对应刀模确认。','PPT 第2页','差异')
        if size and val('形状') in ('矩形','长方形','正方形') and bleed is not None:
            alert('含出血画板',f'按项目每边 {bleed:g} mm 计算为 {size[0]+2*bleed:g} × {size[1]+2*bleed:g} mm。','项目参数与 PPT 第2页','计算值')
    if '条码' in process+extra_fields or val('条码')=='是':
        word('条码','取消群组、解锁、转单黑、转曲，白底 26 × 10 mm。',1,7)
    if re.search('建筑|牌匾|地标|古建|楼阁|三孔桥|古桥|寺庙|城门',elements+extra_fields+product) or val('建筑')=='是':
        word('建筑审核对照图','画真实建筑时附对应实景照片。原有题字按实景保留并核对顺序。虚构设定先核实是否对应实景。',21,22,24,kind='按条件')
    if re.search('烫金|活版|压凹',process):
        word('独立工艺版','烫金、活版及皮面本封面压凹使用矢量、粗线字，最细线须大于 0.2 mm。填充和轮廓按色拆版，一色一版，重叠部分下层挖空。',48,49,50,51,53)
        width=mm(val('工艺线宽'))
        if width is not None and width<=.2:alert('工艺线宽','最细线必须大于 0.2 mm，恰好 0.2 mm 也不满足。','Word · 烫金版等','冲突')
    if '悬浮盒' in pack:
        word('悬浮盒外套刀版','9 cm、11 cm 均用固定刀线，开窗距包装边缘至少 15 mm，不露 7 mm 边框。尺寸超出时采用背板加外包装。',13,14,17)
        alert('包装刀版','需索取所选规格的工厂原版并核实净空，资源库只有示意。','Word · 包装规范')
        m=re.search(r'(?<!\d)(9|11|90|110)\s*(cm|厘米|mm|毫米)',pack,re.I)
        if m and size and mm(m[0]) in (90,110) and max(size[:2])>mm(m[0])-14:
            alert('包装净空','按两侧边框各 7 mm 估算，主体可能放不下，需用实物验证。','Word · 包装规范','风险')
        if mm(val('开窗边距')) is not None and mm(val('开窗边距'))<15:alert('开窗边距','小于 15 mm。','Word · 包装规范','冲突')
    if '挂钩盒' in pack:
        word('挂头、连接处与圆孔','挂钩高度 ≤80 mm，连接处宽 ≥10 mm，圆形挂孔直径 ≥8 mm。',13,15)
        for key,minimum,maximum in [('挂钩高度',0,80),('连接处宽度',10,math.inf),('圆形挂孔直径',8,math.inf)]:
            n=mm(val(key))
            if n is not None and not minimum<=n<=maximum:alert(key,'当前值不符合挂钩盒限值。','Word · 包装规范','冲突')
    if re.search('建模|白模',product+process+extra_fields,re.I) or 'OBJ' in fmt or '白模' in fmt or val('建模')=='是':
        slide('高精度白模','建模项目附较高精度白模。原页写作“ojb”，请确认是否指 OBJ，不能据此强制所有产品建模。',5,kind='按条件')
    word_count=len(rows)
    if re.search('镂空本|笔记本|本子|皮面本',product):
        word('印刷画面和成品轮廓','轮廓与图案分开，保留圆角位置的完整画面，预留 3 mm 出血。',26,32)
    if '镂空本' in product:
        word('封1至封4','封1开窗左右和上方留 15 mm，下方留 130 mm。装饰线框至少 2 mm，封2开窗四边比封1各大 3 mm。',26,29)
        word('内芯正反面','常规 140 × 210 mm。正反面完整图不带刀线，反面图案镜像、文字正向。写字线用浅色，植物由小到大逐层展开。',26,27,34)
        word('逐层雕刻刀线','常规 9 层 × 5 张，前 8 层雕刻，最后 5 张不刻。全镂空款最后 5 张也做刀线。每层一张整体图、一套无重复刀线，跨层套准。',26,27,42,44)
        word('镂空连接细节','最窄 0.6 mm，过近可合并。独立支撑时边缘连接最粗处达到 2 mm、枝干 1.5 mm、单叶连接至少 1 mm。',26,36,38,40)
        if size and size[:2]!=[140,210]:alert('尺寸','非常规本型，请核准书脊与开窗。','Word · 镂空本','差异')
        if '全镂空' in product+process+extra_fields:add('项目推导','末层雕刻','本款应制作第 9 层刀线。','Word · 镂空本')
    if '纸雕明信片' in product:
        word('明信片主体及雕刻刀线','成品不超过 105 × 165 mm，刀线最窄 0.6 mm，低于此值可不刻。外侧仅一两个连接点时连接处宽至少 3 mm，面积大时增加连接点。',62,63)
        word('卡头','套用固定刀版文件。',62,63)
        alert('卡头刀版','两份资料没有可直接使用的工厂卡头刀版，请另取原件。','Word · 纸雕明信片')
        if size:
            bad=any(x>limit for x,limit in zip(sorted(size[:2]),[105,165]))
            alert('成品尺寸',f'{size[0]:g} × {size[1]:g} mm '+('超过' if bad else '未超过')+' 105 × 165 mm。','Word · 纸雕明信片','冲突' if bad else '尺寸范围内')
        else:alert('成品尺寸','需给出净宽高，不能把最大尺寸当成默认值。','Word · 纸雕明信片')
    if '胶片明信片' in product:
        word('九宫格纸卡刀线与整片胶片','九宫格按模板，刀线间隔至少 5 mm。胶片图案做成整体，距边留 4–5 mm 粘接。',59,60,kind='规范' if '九宫格' in product else '按条件')
    if '手提袋' in product:
        word('侧面与粘口','无腰线款 240 × 240 × 80 mm 及以上。文字分置粘口两边，避免跨缝图案。',65,66,kind='规范' if '无腰线' in product+extra_fields else '按条件')
        word('打孔穿绳位置','常规小于 240 × 240 × 80 mm 的穿绳款，孔距上边 20 mm，避让重要图文。',65,68,kind='规范' if '穿绳' in product+extra_fields else '按条件')
    if re.search('帆布袋|托特包',product):
        word('袋身图案','袋口距边 30 mm 的缝线处避开主要图案和文字。',69,70)
    if '无纺布' in spec and '袋' in product:
        word('袋身矢量图和分色版','图案单层、无重叠、按色拆分。线宽至少 0.3 mm、间隔至少 0.5 mm、图示镂空至少 0.8 mm。侧底留 80 mm，正侧顶部留 40 mm，侧面示意要求大于 40 mm 且中间 30 mm 留空。',72,76)
        if re.search('丝印|丝网印刷',process):
            word('丝印选色','底布在 20 种中选，印刷色在 9 种中选，最多 2 种印色。',72,73)
            if re.fullmatch(r'\d+\s*色?',str(val('印色数'))) and int(re.search(r'\d+',str(val('印色数')))[0])>2:alert('印色数','丝印超过两种印色，须减色或重新选择工艺。','Word · 无纺布袋','冲突')
            elif plan and len(set(plan.get('用色',[])))>2:alert('印色数','显示色超过两种，需分清布色和实际印色。','Word · 无纺布袋')
        elif '胶印' in process:word('淋膜胶印选色','可四色印刷，手提绳从固定 20 种颜色中选。',72,75)
        else:alert('袋身工艺','请确定丝印或淋膜胶印，二者的颜色限制不同。','Word · 无纺布袋')
    if '杯' in product:word('杯身图案展开','避免围一圈连续线，主图不能在接缝断开。',78,79)
    if '卡套' in product:
        word('卡套 PDF 与配件参考图','另附 PDF，增加 3 mm 出血；给工厂配件图示。',81,82,83)
        if fmt and 'PDF' not in fmt:alert('交付格式','卡套清单需补 PDF。','Word · 卡套','差异')
    page_count=len(rows)
    if '冰箱贴' in product:
        if re.search('金属|锌合金|铜|铁质|不锈钢',spec):slide('金属冰箱贴','组合效果、正背面及磁铁位置、凹凸金属底版、UV 分色和挂件拆分。按实际结构取舍。',6)
        elif re.search('亚克力|亚克利|亚克力板|PMMA',spec,re.I):slide('亚克力冰箱贴','底层、中间层、表层、组合效果、异形轮廓。仅活动款补转动结构、挡片和内件。',7)
        elif '木' in spec:
            slide('木制冰箱贴','底板、中层、顶层的实测尺寸和组合效果，附纹理对应。',12)
            slide('木贴包装','如含包装，参照背卡与外盒展开，分别标注压痕、出血及刀线。',14)
        else:alert('冰箱贴材质','先确认金属、亚克力、木制或其他结构，再选择对应案例。','PPT 第6、7、12、14页')
    elif '钥匙扣' in product:
        if re.search('亚克力|亚克利|PMMA',spec,re.I):slide('亚克力钥匙扣','轮廓图、长宽、挂孔、五金连接件及装配效果。',8,9)
        else:alert('钥匙扣材质','第 8、9 页只示范亚克力款，其他材料另核工艺。','PPT 第8、9页')
    elif '毛绒' in product:slide('毛绒文创','正侧背面、尺寸、绣花、面料、裁片与五金。功能款补拉链、内袋或内置部件位置。',10,11)
    elif re.search('胸针|袖扣|领带夹',product):slide('商务配饰','正反面、尺寸、材质、表面工艺及佩戴效果。页面标题与配饰示例不同，按实物选用。',13)
    elif re.search('雨伞|晴雨伞|遮阳伞',product):slide('伞面与配件','展开图、展开与收纳尺寸、面料和骨架、把手、伞套及特殊效果。',15)
    elif '折扇' in product:
        slide('扇面刀模','按规格和面数提供可延展的印刷图案。单面小折扇示例为 5 mm 出血，不能套到所有扇型。',16)
        if small and bleed is not None and bleed!=5:alert('扇面出血','单面小折扇案例为 5 mm，项目值不同，请以实际厂版核准。','PPT 第16页','差异')
        else:alert('折扇刀模','确认扇型、正反面和出血，索取实际刀模。','PPT 第16页')
    elif '丝巾' in product:slide('丝巾印花','正反面展开、尺寸、面料、工艺、主辅色与色卡。',17)
    elif re.search('竹木拼图|木竹拼图|木制拼图|木质拼图|木拼图',product) or ('拼图' in product and re.search('竹|木',spec)):
        slide('竹木拼图','组合效果、逐件分解工程图、零件名称、数量、长深高和备注。',18,19)
    dedicated=len(rows)>page_count
    custom_matched=False
    if custom_index and product:
        for item in custom_index.get('专项规范',[]):
            if not isinstance(item,dict) or item.get('来源类型')=='资源库原件':continue
            kws=[k for k in item.get('关键词',[]) if isinstance(k,str) and k.strip()]
            if any(k in product or k in spec for k in kws):
                url=str(item.get('网址','')).strip()
                src=f"{item.get('编号','SPEC')} · {item.get('依据') or item.get('来源类型','扩展索引')}"+(f"（{url}）" if url else '')
                add('扩展索引',str(item.get('品类',product)),str(item.get('规则要点','')),src)
                ev={'位置':f"扩展索引 · {item.get('编号','SPEC')}",'品类':item.get('品类',product),'来源类型':item.get('来源类型',''),'依据':item.get('依据',''),'网址':url,'原文':item.get('规则要点','')}
                if ev not in hits:hits.append(ev)
                custom_matched=True
    if len(rows)==word_count and not dedicated and not custom_matched and product:
        alert('专项覆盖','未定位到该款的专用规则或示意，先核对品类和工厂要求。','两份资料')
    if '镂空本' in product or '纸雕明信片' in product:
        w=mm(val('最窄刀线'))
        if w is not None and w<.6:alert('最窄刀线','不足 0.6 mm，需加宽、合并或省略对应雕刻。','Word · 镂空本及纸雕明信片','冲突')
    if '九宫格' in product and '胶片' in product:
        w=mm(val('刀线间隔'))
        if w is not None and w<5:alert('刀线间隔','九宫格间隔不能小于 5 mm。','Word · 胶片明信片','冲突')
    if '折页' in process:add('方案建议','折页与对位','补充内外面、展开、折位及窗口套准检查。','所选方案工艺推导')
    if not val('包装') and '冰箱贴' in product:alert('包装范围','是否包含悬浮盒、背卡或外包装？未确定前不制作整套包装。','Word · 包装规范')
    return {'产品':product or '待确认','方案':plan['编号'] if plan else None,'制作项':rows,'参数核对':checks,'有专项示意':dedicated or custom_matched,
            '证据':hits,'文件校验':FILES,'未索引':unindexed_extra}

def summaries(d,chosen=None,custom_index=None):
    db=library()
    plans=d.get('方案',[])
    if chosen is not None:
        plans=[a for a in plans if a.get('编号')==chosen]
        if len(plans)!=1:raise ValueError('无法定位所选方案')
    return {a['编号']:compare(d,a,db,custom_index=custom_index) for a in plans} if plans else {'基础':compare(d,None,db,custom_index=custom_index)}
def markdown(title,reports):
    def safe(x):return str(x).replace('|','｜').replace('\n',' ')
    lines=['# '+safe(title)+' · 制作清单与规范','','适用于项目规划，未检查实际工程文件。规范与项目要求优先核对，示例内容按实际结构取舍。']
    if len(reports)>1:lines+=['','尚未选定方向。下列各版互为备选，只执行最终选定的一版。']
    for k,r in reports.items():
        lines+=['','## '+safe(k)+' · '+safe(r['产品']),'']
        if not r['有专项示意']:lines+=['未匹配 PPT 专项产品示意。仅引用与当前项目相关的通用或条件要求。','']
        if r['参数核对']:
            lines+=['### 参数差异与缺件','']
            for x in r['参数核对']:lines.append('- **'+x['结果']+' · '+safe(x['项目'])+'**　'+safe(x['说明'])+'（'+x['依据']+'）')
        lines+=['','### 制作部分与依据','','| 类型 | 制作部分 | 要求或动作 | 来源 |','|---|---|---|---|']
        for x in r['制作项']:lines.append('| '+' | '.join(safe(x[j]) for j in ['类别','制作部分','规范或动作','依据'])+' |')
    lines+=['','## 设计资源库','','文件按 SHA-256 校验。Word 引用按原章节，PPT 按幻灯片顺序。原文摘录及文件校验值见同目录 JSON。','']
    lines.extend('- '+name for name in FILES)
    return '\n'.join(lines)+'\n'
def write_scope(d,reports,out):
    (out/'制作清单.md').write_text(markdown(d.get('项目','文创项目'),reports),'utf8')
    (out/'制作清单.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2,allow_nan=False),'utf8')

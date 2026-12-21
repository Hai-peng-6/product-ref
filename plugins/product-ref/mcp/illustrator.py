"""Typed Illustrator jobs, restricted to fresh CMYK documents in a dedicated workspace."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from photoshop import schema, component, need, inside, sha

HERE=Path(__file__).resolve().parent
if not (HERE/'geometry.py').is_file():
    sys.path.insert(0,str(HERE.parent/'skills/wenchuang-design/scripts'))
import geometry

NUMBER={'type':'number'}
STRING={'type':'string','minLength':1,'maxLength':96}
def array(item,lo,hi):
    return {'type':'array','minItems':lo,'maxItems':hi,'items':item}

CMYK=array(NUMBER,4,4)
BASE={'kind':{'enum':['rect','ellipse','path'],'type':'string'},'box':array(NUMBER,4,4),
      'radius':NUMBER,'nodes':array(array(NUMBER,2,6),2,512),'closed':{'type':'boolean'}}
ITEM=schema({**BASE,'kind':{'enum':['rect','ellipse','path','text','boolean'],'type':'string'},
             'name':STRING,'fill':CMYK,'stroke':CMYK,'mm':NUMBER,
             'op':{'enum':['union','subtract','intersect','exclude'],'type':'string'},
             'inputs':array(schema(BASE,['kind']),2,2),'at':array(NUMBER,2,2),
             'font':STRING,'text':{'type':'string','maxLength':120},'size':NUMBER},['kind','name'])
COMPOSE=schema({'output':STRING,'width_mm':NUMBER,'height_mm':NUMBER,'bleed_mm':NUMBER,
                'layers':array(schema({'name':STRING,'items':array(ITEM,1,500)},['name','items']),1,30)},['output','width_mm','height_mm','layers'])
INSPECT=schema({'output':STRING},['output'])
TOOLS=[
    dict(name='studio_ai_compose',description='New Illustrator CMYK document in mm. Layers back to front. Rect/ellipse box=[x,y,w,h], path nodes=[x,y] or [x,y,leftX,leftY,rightX,rightY]. Pathfinder operands back then front. Outline text. Reopen AI, check geometry and export PDF/SVG/PNG. Never overwrite.',inputSchema=COMPOSE,annotations={'destructiveHint':False,'openWorldHint':False,'idempotentHint':False}),
    dict(name='studio_ai_inspect',description='Reopen an Illustrator job copy, compare SHA-256, paths and measured dimensions. Connect Illustrator first.',inputSchema=INSPECT,annotations={'readOnlyHint':True,'openWorldHint':False})]


def workspace():
    path=os.getenv('WENCHUANG_AI_ROOT')
    cfg=HERE/'ai_workspace.json'
    if not path and cfg.is_file():
        path=json.loads(cfg.read_text('utf-8-sig'))['root']
    need(path,'请先配置 -IllustratorRoot')
    p=Path(path)
    need(p.is_absolute() and p.is_dir() and not str(p).startswith('\\\\'),'须使用本地专用工作区')
    p=p.resolve()
    need(p!=p.parent and '设计资源库' not in p.parts and not HERE.is_relative_to(p),'须使用独立工作区')
    return p


def number(n,lo,hi):
    need(type(n) in (int,float) and math.isfinite(n) and lo<=n<=hi,'尺寸、坐标或色值越界')
    return n


def sequence(a,lo,hi):
    need(type(a) is list and lo<=len(a)<=hi,'列表长度不合法')
    return a


def keys(d,req,opt=()):
    need(type(d) is dict and set(req)<=d.keys()<=set(req)|set(opt),'工作单字段缺失或未获支持')


def shape(p,closed=False):
    need(type(p) is dict,'图元无效')
    kind=p.get('kind')
    if kind in ('rect','ellipse'):
        keys(p,['kind','box'],['radius'] if kind=='rect' else [])
        x,y,w,h=sequence(p['box'],4,4)
        for v in (x,y):number(v,-3000,3000)
        for v in (w,h):number(v,0.01,3000)
        number(p.get('radius',0),0,min(w,h)/2)
    else:
        need(kind=='path','图元类型无效')
        keys(p,['kind','nodes','closed'])
        need(type(p['closed']) is bool and (not closed or p['closed']),'刀线及布尔输入必须闭合')
        nodes=sequence(p['nodes'],3 if p['closed'] else 2,512)
        for n in nodes:
            need(len(sequence(n,2,6)) in (2,6),'节点需要 2 或 6 个坐标')
            for v in n:number(v,-3000,3000)
        need(len({tuple(n[:2]) for n in nodes})==len(nodes),'不要重复锚点，请用 closed 闭合')
        if p['closed'] and all(len(n)==2 for n in nodes):
            pts=[tuple(n) for n in nodes]
            bad=geometry.conflicts({'CUT':geometry.edges(pts+[pts[0]])})
            need(not bad,'路径自交或退化 '+str(sorted(bad)))


def cut(name):
    return name.upper().startswith(('CUT','刀线','刀版'))


def validate(tool,args):
    need(tool in ('studio_ai_compose','studio_ai_inspect'),'未知 AI 操作')
    if tool=='studio_ai_inspect':
        keys(args,['output'])
        component(args['output'])
        return
    keys(args,COMPOSE['required'],['bleed_mm'])
    component(args['output'])
    for key in ('width_mm','height_mm'):number(args[key],5,1500)
    number(args.get('bleed_mm',0),0,50)
    names=set()
    seen=set()
    printable=False
    for layer in sequence(args['layers'],1,30):
        keys(layer,['name','items'])
        lname=component(layer['name']).upper()
        need(lname not in names,'图层不可重名')
        names.add(lname)
        is_cut=cut(lname)
        printable |= not (is_cut or lname.startswith(('GUIDE','NOTE')))
        for obj in sequence(layer['items'],1,500):
            need(type(obj) is dict,'对象无效')
            key=component(obj.get('name')).casefold()
            need(key not in seen,'对象名称必须唯一')
            seen.add(key)
            need(len(seen)<=1000,'对象过多')
            need('fill' in obj or 'stroke' in obj,'必须设置 CMYK 填色或描边')
            for field in ('fill','stroke'):
                if field in obj:
                    for v in sequence(obj[field],4,4):number(v,0,100)
            need(('mm' in obj)==('stroke' in obj),'描边与线宽必须一起给出')
            if 'stroke' in obj:
                width=number(obj['mm'],0.01,60)
                if lname.startswith(('FOIL','烫金')):need(width>0.2,'烫金线须大于 0.2 mm')
                if lname.startswith(('SCREEN','丝印')):need(width>=0.3,'丝印线须达到 0.3 mm')
            p={k:v for k,v in obj.items() if k not in ('name','stroke','mm','fill')}
            if is_cut:need('stroke' in obj and 'fill' not in obj,'刀线须为无填充描边')
            if p.get('kind')=='boolean':
                keys(p,['kind','inputs','op'])
                need(p['op'] in ('union','subtract','intersect','exclude'),'未知布尔操作')
                for src in sequence(p['inputs'],2,2):shape(src,True)
            elif p.get('kind')=='text':
                keys(p,['kind','at','text','font','size'])
                need(not is_cut and isinstance(p['text'],str) and 0<len(p['text'])<=120 and p['text'].isprintable(),'无效文本或文字误入刀线')
                component(p['font'])
                for v in sequence(p['at'],2,2):number(v,-3000,3000)
                number(p['size'],0.5,150)
            else:
                shape(p,is_cut or 'fill' in obj)
    need(printable,'须至少提供一个可印刷图层')


def _stage(tmp):
    p=tmp/'stage.txt'
    try:
        return p.read_text('utf-8').strip() if p.is_file() else ''
    except OSError:
        return ''


def native(app,job,tmp,create):
    args={**job,'create':create,'dir':tmp.as_posix()}
    script=(HERE/'illustrator.jsx.in').read_text('utf8')
    before=int(app.Documents.Count)
    action='新建并保存' if create else '复开只读检查'
    try:
        answer=str(app.DoJavaScript(script.replace('/*JOB*/',json.dumps(args,ensure_ascii=True,allow_nan=False))))
    except Exception as exc:
        hr=getattr(exc,'hresult',None)
        code=f'0x{hr & 0xffffffff:08X}' if hr is not None else '无'
        err=RuntimeError(f'Illustrator RPC 中断（{action}，最后阶段 {_stage(tmp) or "未知"}）错误码 {code}，{type(exc).__name__}')
        err.hresult=hr
        raise err from exc
    need(int(app.Documents.Count)==before,'文档数量变化，请核对 Illustrator 窗口')
    need(answer=='OK','Illustrator '+answer[:400])
    rows=(tmp/'paths.txt').read_text('utf-8-sig').splitlines()
    need(len(rows)>=5 and rows[0]=='OK','路径回读失败')
    w,h,lc,pc=map(float,rows[1:5])
    layers=[]
    paths=[]
    for line in rows[5:]:
        a=line.split('|')
        if a[0]=='L':
            layers.append(unquote(a[1]))
            continue
        _,layer,name,closed,area,fill,stroke,mm,nodes=a
        paths.append(dict(layer=unquote(layer),name=unquote(name),closed=closed=='1',area=float(area),
            fill=list(map(float,fill.split(','))) if fill else None,stroke=list(map(float,stroke.split(','))) if stroke else None,
            mm=float(mm),nodes=[list(map(float,n.split(','))) for n in nodes.split(';')]))
    need(len(paths)==pc>0 and len(layers)==lc,'回读路径数或图层数不符')
    return dict(width_mm=w,height_mm=h,layers=layers,paths=paths)


def rgb(ink):
    if ink is None:
        return 'none'
    return '#'+''.join('%02x'%round(255*(1-v/100)*(1-ink[3]/100)) for v in ink[:3])


def path_data(line):
    points=line['nodes']
    need(len(points)>=2,'路径为空或单点')
    def pt(v):
        return ' '.join(str(round(x,4)) for x in v)
    pieces=['M'+pt(points[0][:2])]
    for i,a in enumerate(points if line['closed'] else points[:-1]):
        b=points[(i+1)%len(points)]
        if pt(a[4:])==pt(a[:2]) and pt(b[2:4])==pt(b[:2]):
            if i<len(points)-1:
                pieces.append('L'+pt(b[:2]))
        else:
            pieces.append('C'+pt(a[4:]+b[2:4]+b[:2]))
    return ' '.join(pieces)+(' Z' if line['closed'] else '')


def rect_area(obj):
    if not all(p['kind']=='rect' and not p.get('radius') for p in obj['inputs']):
        return None
    (x,y,w,h),(a,b,c,d)=[p['box'] for p in obj['inputs']]
    common=max(0,min(x+w,a+c)-max(x,a))*max(0,min(y+h,b+d)-max(y,b))
    return dict(union=w*h+c*d-common,intersect=common,subtract=w*h-common,exclude=w*h+c*d-2*common)[obj['op']]


def check_geometry(job,drawing):
    w,h=job['width_mm'],job['height_mm']
    need(abs(drawing['width_mm']-w)<.01 and abs(drawing['height_mm']-h)<.01,'复开画板尺寸偏差超过 0.01 mm')
    layers=job['layers']
    need(drawing['layers']==[p['name'] for p in reversed(layers)],'图层名称或顺序不符')
    by_name={}
    for p in drawing['paths']:
        by_name.setdefault((p['layer'],p['name']),[]).append(p)
    svg=ET.Element('svg',xmlns='http://www.w3.org/2000/svg',width=f'{w}mm',height=f'{h}mm',viewBox=f'0 0 {w} {h}')
    results=[]
    process=[]
    for layer in layers:
        name=layer['name']
        g=ET.SubElement(svg,'g',id=name)
        proc=name.upper().startswith(('FOIL','SCREEN','烫金','丝印')) or cut(name)
        for obj in layer['items']:
            group=by_name.pop((name,obj['name']),[])
            need(group,'复开缺少对象 '+obj['name'])
            parts=[]
            for p in group:
                for k in ('stroke','fill'):
                    v=p[k]
                    if k in obj:
                        need(v is not None and len(v)==4 and max(abs(a-b) for a,b in zip(v,obj[k]))<.1,'CMYK 复核失败 '+obj['name'])
                    else:
                        need(v is None,'存在额外描边或填色 '+obj['name'])
                need(abs(p['mm']-obj.get('mm',0))<.001,'实测线宽不符 '+obj['name'])
                need(not cut(name) or p['closed'],'刀线未闭合')
                parts.append(path_data(p))
            if obj['kind'] in ('rect','ellipse'):
                x,y,b,c=obj['box']
                pts=group[0]['nodes']
                bbox=[min(q[0] for q in pts),min(q[1] for q in pts),max(q[0] for q in pts),max(q[1] for q in pts)]
                need(max(abs(u-v) for u,v in zip(bbox,[x,y,x+b,y+c]))<.01,'实测尺寸不符 '+obj['name'])
            if obj['kind']=='path':
                actual=group[0]['nodes']
                need(len(actual)==len(obj['nodes']) and group[0]['closed']==obj['closed'],'路径点数或闭合错误')
                for i,(q,z) in enumerate(zip(obj['nodes'],actual)):
                    expect=q*3 if len(q)==2 else q
                    # Illustrator can discard the two unused handles of an open curve.
                    use=[0,1]
                    if obj['closed'] or i>0:use.extend([2,3])
                    if obj['closed'] or i<len(actual)-1:use.extend([4,5])
                    need(max(abs(expect[k]-z[k]) for k in use)<.01,f"路径锚点或控制点不符 {obj['name']} 节点 {i} {expect} 与 {z}")
            if obj['kind']=='boolean':
                expected=rect_area(obj)
                actual=abs(sum(p['area'] for p in group))
                if expected is not None:
                    need(expected>0 and abs(actual-expected)<=max(.01,expected*1e-5),'布尔运算面积偏差 '+obj['name'])
                results.append(dict(name=obj['name'],operation=obj['op'],measured_mm2=round(actual,4),expected_mm2=expected))
            # A compound path retains holes. Separate text glyphs use their native winding.
            tag=ET.SubElement(g,'path',d=' '.join(parts),fill=rgb(obj.get('fill')),stroke=rgb(obj.get('stroke')))
            tag.set('data-name',obj['name'])
            if 'stroke' in obj:
                tag.set('stroke-width',str(obj['mm']))
        if proc:
            process.append(name)
    need(not by_name,'存在未声明对象')
    # Artwork may include deliberate overlaps. Audit manufacturing layers independently.
    if process:
        clone=ET.fromstring(ET.tostring(svg))
        for g in list(clone):
            if g.get('id') not in process:clone.remove(g)
        *_,issues=geometry.svg_data(clone)
        need(not issues,'工艺或刀线冲突 '+'；'.join(sorted(issues)[:4]))
    # Independent full-SVG delivery re-check. Process layers stay strict above; artwork
    # overlap is only flagged when two strokes coincide (see geometry.svg_data).
    *_,full=geometry.svg_data(svg)
    if any(e.tag.split('}')[-1]=='text' for e in svg.iter()):
        full.add('有未转曲文字，请检查转曲')
    return svg,results,sorted(full)


def _extgstate(resources,name):
    if resources is None:
        return None
    eg=resources.get('/ExtGState')
    if eg is None:
        return None
    if hasattr(eg,'get_object'):eg=eg.get_object()
    obj=eg.get(name) if hasattr(eg,'get') else None
    if obj is None:
        return None
    if hasattr(obj,'get_object'):obj=obj.get_object()
    return obj


def _gs_advanced(gs):
    """True only when a graphics state actually uses transparency, blend, mask or overprint.

    Illustrator emits a benign default `/gs /GS0` (normal blend, full opacity, no mask);
    that must not be reported as an advanced instruction.
    """
    if gs is None:
        return False
    def get(k,default=None):
        if not hasattr(gs,'get'):return default
        v=gs.get(k,default)
        if hasattr(v,'get_object'):v=v.get_object()
        return v
    bm=str(get('/BM','/Normal'))
    if bm not in ('/Normal','/Compatible'):return True
    def num(v):
        try:return float(v)
        except (TypeError,ValueError):return None
    ca=num(get('/CA',1));ca2=num(get('/ca',1))
    if (ca is not None and ca<1) or (ca2 is not None and ca2<1):return True
    smask=get('/SMask')
    if smask is not None and str(smask)!='/None':return True
    if get('/OP')==True or get('/op')==True:return True
    return False


def pdf_check(path,job,normalize):
    from pypdf import PdfReader,PdfWriter
    from pypdf.generic import RectangleObject, ContentStream
    unit=72/25.4
    w,h,b=[job.get(k,0) for k in ('width_mm','height_mm','bleed_mm')]
    if normalize:
        # Illustrator exports a physically enlarged page, then mark the inner net-size box.
        r=PdfReader(str(path.with_name('sheet.pdf')))
        need(len(r.pages)==1,'画板数量不符')
        writer=PdfWriter()
        page=writer.add_page(r.pages[0])
        m=page.mediabox
        need(abs(float(m.width)/unit-w-2*b)<.01 and abs(float(m.height)/unit-h-2*b)<.01,'导出未含完整出血尺寸')
        page.bleedbox=RectangleObject(list(m))
        page.cropbox=RectangleObject(list(m))
        page.trimbox=RectangleObject([float(m[i])+b*unit*(1 if i<2 else -1) for i in range(4)])
        page.pop('/ArtBox',None)
        with path.open('xb') as out:writer.write(out)
    r=PdfReader(str(path))
    page=r.pages[0]
    t,bl=page.trimbox,page.bleedbox
    sizes=[float(t.width)/unit,float(t.height)/unit]
    margins=[(float(t[j])-float(bl[j]))/unit*(1 if j<2 else -1) for j in range(4)]
    need(max(abs(n-target) for n,target in zip(sizes+margins,[w,h,b,b,b,b]))<.01,'PDF 成品或出血核对失败')
    ops=ContentStream(page.get_contents(),r).operations
    need(any(op in b's S B B* b b* f f* F'.split() for a,op in ops),'PDF 没有可印路径')
    need(not any(op in (b'rg',b'RG',b'TJ',b'Tj',b"'",b'"') for a,op in ops),'存在 RGB 或未转曲文字')
    findings=[]
    resources=page.get('/Resources')
    if hasattr(resources,'get_object'):resources=resources.get_object()
    for a,op in ops:
        if op in (b'sh',b'INLINE IMAGE',b'scn',b'SCN'):
            findings.append('渐变、透明或高级色彩指令需复核');break
        if op==b'gs' and a:
            gs=_extgstate(resources,a[0])
            if gs is None or _gs_advanced(gs):
                findings.append('渐变、透明或高级色彩指令需复核');break
    return dict(trim_mm=[round(x,4) for x in sizes],bleed_mm=[round(x,4) for x in margins],findings=findings)


def operate(app,name,args):
    validate(name,args)
    root=workspace()
    dest=inside(root,args['output'])
    create=name=='studio_ai_compose'
    filenames=('master.ai','print.pdf','paths.svg','preview.png')
    if create:
        need(not dest.exists(),'任务目录已存在，请使用新名称')
        job={'bleed_mm':0,**args}
    else:
        manifest=inside(dest,'verification.json')
        need(manifest.stat().st_size<5000000,'工作单过大')
        record=json.loads(manifest.read_text('utf8'))
        job=record['job']
        validate('studio_ai_compose',job)
        need(job['output']==args['output'],'任务目录名不符')
        for f in filenames:
            need(sha(inside(dest,f))==record['files'][f],'文件已更改 '+f)
    with tempfile.TemporaryDirectory(prefix='WS_AI_',ignore_cleanup_errors=True) as td:
        tmp=Path(td).resolve()
        if not create:
            shutil.copyfile(inside(dest,'master.ai'),tmp/'master.ai')
            need(sha(tmp/'master.ai')==record['files']['master.ai'],'AI 副本不一致')
        drawing=native(app,job,tmp,create)
        svg,results,svg_findings=check_geometry(job,drawing)
        digest=hashlib.sha256(json.dumps(drawing,ensure_ascii=True,sort_keys=True).encode()).hexdigest()
        pdf=pdf_check((tmp if create else dest)/'print.pdf',job,create)
        pdf_findings=pdf.get('findings',[])
        deliverable=not (svg_findings or pdf_findings)
        info=dict(version=str(app.Version),geometry_sha256=digest,paths=len(drawing['paths']),
                  layers=drawing['layers'],boolean=results,
                  reopened=True,deliverable=deliverable,
                  svg_findings=svg_findings,pdf=pdf)
        if create:
            from PIL import Image
            with Image.open(tmp/'preview.png') as im:
                need(im.format=='PNG' and im.width>1 and im.height>1,'预览无效')
                im.verify()
            ET.ElementTree(svg).write(tmp/'paths.svg',encoding='utf-8',xml_declaration=True)
            need(ET.parse(tmp/'paths.svg').getroot().get('viewBox')==svg.get('viewBox'),'SVG 文件复开失败')
            record={'job':job,'files':{f:sha(tmp/f) for f in filenames},'readback':info}
            dest.mkdir(exist_ok=False)
            for f in filenames:
                with (tmp/f).open('rb') as src,(dest/f).open('xb') as target:shutil.copyfileobj(src,target)
                need(sha(dest/f)==record['files'][f],'导出文件写入错误')
            with (dest/'verification.json').open('x',encoding='utf8') as file:
                json.dump(record,file,ensure_ascii=False,indent=2)
        else:
            need(digest==record['readback']['geometry_sha256'],'AI 复开路径不一致')
        return dict(output=str(dest),**info)


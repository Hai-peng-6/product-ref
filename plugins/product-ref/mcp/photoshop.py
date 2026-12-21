"""Constrained Photoshop recipes. The client never supplies script text or absolute paths."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import tempfile
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
LIMIT = 36_000_000
NAMES = re.compile(r'[\w\u4e00-\u9fff ()（）.·+-]{1,96}')
PIXEL = {'type':'integer', 'minimum':0, 'maximum':16000}
POINT = {'type':'array','items':PIXEL,'minItems':2,'maxItems':2}
POLYGON = {'type':'array','items':POINT,'minItems':3,'maxItems':512}
TEXT = {'type':'string','minLength':1,'maxLength':240}


def schema(props,required):
    return dict(type='object',properties=props,required=required,additionalProperties=False)


LAYER = schema({
    'source':dict(TEXT,description='Workspace-relative RGB JPEG or PNG. No resizing.'),
    'name':TEXT, 'visible':{'type':'boolean'},'locked':{'type':'boolean'},
    'opacity':{'type':'integer','minimum':1,'maximum':100},
    'x':{'type':'integer'}, 'y':{'type':'integer'},
    'rect':dict(type='array',items=PIXEL,minItems=4,maxItems=4),
    'polygon':POLYGON, 'holes':dict(type='array',items=POLYGON,maxItems=12)
},['source','name'])
COMPOSE=schema({'output':dict(TEXT,description='New folder name under the configured workspace.'),
                'width':PIXEL,'height':PIXEL,'ppi':{'type':'integer','minimum':1,'maximum':1200},
                'layers':dict(type='array',items=LAYER,minItems=1,maxItems=40,
                              description='Bottom to top. x/y = canvas offset. Optional rect [left,top,right,bottom] or polygon mask in canvas px, holes subtract polygons.'),
                'coverage':schema({'rect':LAYER['properties']['rect'],'layers':dict(type='array',items=TEXT,minItems=2,maxItems=40)},['rect','layers']),
                'background':{'type':'string','enum':['white','transparent']}},['output','width','height','layers'])
INSPECT=schema({'output':dict(TEXT,description='Existing job folder. Only its verified project.psd is inspected.')},['output'])
TOOLS=[
    dict(name='studio_ps_compose',description='In desktop Photoshop create a new RGB canvas, import named layers, apply editable selection masks, save PSD and PNG previews, reopen and verify. Never overwrites. Call studio_connect for Photoshop first.',inputSchema=COMPOSE,annotations={'destructiveHint':False,'openWorldHint':False,'idempotentHint':False}),
    dict(name='studio_ps_inspect',description='Verify a previous Photoshop job, reopen a temporary copy, read back named layers and masks. No document changes. Call studio_connect first.',inputSchema=INSPECT,annotations={'readOnlyHint':True,'openWorldHint':False})]


def need(value,detail):
    if not value:
        raise ValueError(detail)


def workspace():
    loc=os.getenv('WENCHUANG_PS_ROOT')
    cfg=HERE/'ps_workspace.json'
    if not loc and cfg.is_file():
        loc=json.loads(cfg.read_text('utf-8-sig'))['root']
    need(loc,'未配置 Photoshop 专用工作区，请先设置 -PhotoshopRoot')
    path=Path(loc)
    need(path.is_absolute() and not str(path).startswith('\\\\') and path.is_dir(),'工作区必须是已配置的本地目录')
    path=path.resolve()
    need(path.parent!=path and '设计资源库' not in path.parts and not HERE.is_relative_to(path),'请使用独立工作区')
    return path


def component(name):
    need(isinstance(name,str) and NAMES.fullmatch(name) and name==name.strip(' .') and
         not re.match(r'^(?:CON|PRN|AUX|NUL|COM\d|LPT\d)(?:\.|$)',name,re.I),'文件名无效或存在越界路径')
    return name


def inside(root,name):
    need(isinstance(name,str) and 0<len(name)<=240 and '\\' not in name,'须用工作区内相对路径和正斜杠')
    path=root
    for part in name.split('/'):
        path=path/component(part)
        need(not path.is_symlink() and not getattr(path,'is_junction',lambda:False)() and
             path.resolve().is_relative_to(root) and '设计资源库' not in path.parts,'禁止目录链接及越界访问')
    return path


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def integer(v,lo,hi):
    need(type(v) is int and lo<=v<=hi,'尺寸、坐标、分辨率或不透明度无效')
    return v


def polygon(points,w,h):
    need(type(points) is list and 3<=len(points)<=512,'多边形点数须在 3 到 512 之间')
    for p in points:
        need(type(p) is list and len(p)==2,'像素点须为 [x,y]')
        integer(p[0],0,w)
        integer(p[1],0,h)
    pairs=list(zip(points,points[1:]+points[:1]))
    need(len(set(map(tuple,points)))==len(points) and
         sum(a[0]*b[1]-a[1]*b[0] for a,b in pairs)!=0,'多边形重复点或零面积')
    def side(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    for i,(a,b) in enumerate(pairs):
        for c,d in pairs[i+2:]:
            if a==d:
                continue
            if any(max(a[k],b[k])<min(c[k],d[k]) or max(c[k],d[k])<min(a[k],b[k]) for k in (0,1)):
                continue
            need(side(a,b,c)*side(a,b,d)>0 or side(c,d,a)*side(c,d,b)>0,'蒙版轮廓自交')
    return points


def validate(name,args):
    need(type(args) is dict and name in ('studio_ps_compose','studio_ps_inspect'),'无效的 Photoshop 操作')
    spec=COMPOSE if name=='studio_ps_compose' else INSPECT
    need(set(spec['required'])<=args.keys()<=spec['properties'].keys(),'缺少字段或包含不允许的操作')
    component(args['output'])
    if spec is INSPECT:
        return
    w,h=integer(args['width'],1,16000),integer(args['height'],1,16000)
    need(w*h<=LIMIT,'画布像素数超限')
    integer(args.get('ppi',72),1,1200)
    need(args.get('background','transparent') in ('white','transparent'),'背景无效')
    layers=args['layers']
    need(type(layers) is list and 1<=len(layers)<=40 and w*h*len(layers)<=180_000_000,'图层数或总像素预算超限')
    seen={'base_white'}
    for l in layers:
        need(type(l) is dict and {'source','name'}<=l.keys()<=LAYER['properties'].keys(),'图层字段无效')
        key=component(l['name']).casefold()
        need(key not in seen,'图层重名')
        seen.add(key)
        need(all(type(l.get(k,False)) is bool for k in ('visible','locked')),'可见性和锁定须为布尔值')
        integer(l.get('opacity',100),1,100)
        integer(l.get('x',0),-16000,w-1)
        integer(l.get('y',0),-16000,h-1)
        need(not ('rect' in l and 'polygon' in l),'每层只能指定一种外轮廓')
        if 'rect' in l:
            r=l['rect']
            need(type(r) is list and len(r)==4,'矩形参数无效')
            a,b,c,d=r
            need(integer(a,0,w)<integer(c,0,w) and integer(b,0,h)<integer(d,0,h),'矩形宽高必须为正')
        if 'polygon' in l:
            polygon(l['polygon'],w,h)
        if 'holes' in l:
            need(('rect' in l or 'polygon' in l) and type(l['holes']) is list and len(l['holes'])<=12,'镂空须指定外轮廓，最多 12 个')
            for hole in l['holes']:
                polygon(hole,w,h)
    need(any(l.get('visible',True) for l in layers),'至少一个图层须可见')


    if 'coverage' in args:
        check=args['coverage']
        need(type(check) is dict and set(check)=={'rect','layers'},'覆盖检查须传矩形及图层名')
        names=check['layers']
        need(type(names) is list and 2<=len(names)<=40 and all(type(n) is str for n in names) and
             len(set(names))==len(names) and set(names)<={l['name'] for l in layers if l.get('visible',True) and l.get('opacity',100)==100},'须选择不重复的可见不透明图层')
        r=check['rect']
        need(type(r) is list and len(r)==4,'覆盖区域矩形无效')
        a,b,c,d=r
        need(integer(a,0,w)<integer(c,0,w) and integer(b,0,h)<integer(d,0,h),'覆盖区域越界或为空')


def prepare(root,tmp,args):
    from PIL import Image
    plan={**args,'ppi':args.get('ppi',72),'background':args.get('background','transparent'),'layers':[]}
    files={}
    pixels=0
    for l in args['layers']:
        src=inside(root,l['source'])
        ext=src.suffix.lower()
        need(ext in ('.jpg','.jpeg','.png') and src.is_file() and src.stat().st_size<=128*1024**2,'请使用工作区内的 JPG 或 PNG')
        if src not in files:
            dst=tmp/('source'+str(len(files))+ext)
            shutil.copyfile(src,dst)
            with Image.open(dst) as im:
                need(im.format==('PNG' if ext=='.png' else 'JPEG') and im.mode in ('RGB','RGBA') and
                     im.width*im.height<=LIMIT and getattr(im,'n_frames',1)==1 and im.getexif().get(274,1)==1,'只支持正常方向的单帧 RGB/RGBA 图像')
                im.load()
                files[src]=(dst,im.width,im.height,sha(dst))
        dst,w,h,digest=files[src]
        pixels+=w*h
        x,y=l.get('x',0),l.get('y',0)
        need(pixels<=180_000_000 and x+w>0 and y+h>0,'素材总像素超限或图层超出画布')
        entry={'visible':True,'locked':False,'opacity':100,'x':x,'y':y,'holes':[],**l,
               'path':dst.as_posix(),'width':w,'height':h,'sha256':digest}
        if 'rect' in l:
            a,b,c,d=l['rect']
            entry['polygon']=[[a,b],[c,b],[c,d],[a,d]]
        plan['layers'].append(entry)
    return plan

def run_js(app,plan,temp,create):
    data={**plan,'id':temp.name,'dir':temp.as_posix(),'psd':(temp/'project.psd').as_posix(),'create':create}
    # Never accept arbitrary script/command strings. Only supply checked data to this fixed template.
    template=(HERE/'photoshop.jsx.in').read_text('utf8')
    payload=json.dumps(data,ensure_ascii=True,allow_nan=False,separators=(',',':'))
    before=int(app.Documents.Count)
    answer=str(app.DoJavaScript(template.replace('/*INPUT*/',payload)))
    need(int(app.Documents.Count)==before,'PS 文档数发生变化，请核对当前窗口，禁止自动重放')
    rows=answer.splitlines()
    need(len(rows)>=5 and rows[0]=='OK','Photoshop '+answer[:400])
    width,height,ppi,count=map(float,rows[1:5])
    need(len(rows)==5+count,'回读的图层数不完整')
    layers=[]
    for row in rows[5:]:
        name,visible,locked,opacity,mask,bounds=row.split('|')
        layers.append(dict(name=unquote(name),visible=visible=='1',locked=locked=='1',
                         opacity=int(opacity),mask=mask=='1',bounds=[int(v) for v in bounds.split(',')]))
    return dict(width=int(width),height=int(height),ppi=ppi,layers_top_first=layers)


def verify_output(plan,metadata,temp):
    from PIL import Image
    size=plan['width'],plan['height']
    need((metadata['width'],metadata['height'])==size and abs(metadata['ppi']-plan['ppi'])<0.05,'画布或分辨率与任务不符')
    layers=list(reversed(metadata['layers_top_first']))
    if plan['background']=='white':
        need(layers and layers.pop(0)['name']=='BASE_WHITE','缺白色底层')
    need(len(plan['layers'])==len(layers),'图层数不符')
    files=['project.psd','preview.png']
    with (temp/'project.psd').open('rb') as f:
        need(f.read(6)==b'8BPS\x00\x01','PSD 文件头无效')
    with Image.open(temp/'preview.png') as im:
        need(im.size==size and ('A' not in im.getbands() or im.getchannel('A').getbbox() is not None),'空白预览或尺寸不符')
    for i,(expected,actual) in enumerate(zip(plan['layers'],layers),1):
        need(all(actual[k]==expected[k] for k in ('name','locked','visible','opacity')) and
             actual['mask']==('polygon' in expected),'图层顺序、名称、属性或蒙版不符 '+expected['name'])
        png='part_'+str(i)+'.png'
        files.append(png)
        with Image.open(temp/png) as im:
            need(im.size==size and im.format=='PNG','分件导出尺寸错误')
            area=im.getchannel('A').getbbox() if 'A' in im.getbands() else (0,0,*size)
            need(area is not None,'透明空层 '+expected['name'])
            if actual['mask']:
                xx,yy=zip(*expected['polygon'])
                need(area[0]>=min(xx) and area[1]>=min(yy) and area[2]<=max(xx) and area[3]<=max(yy),
                     '蒙版范围错误 '+expected['name'])
        actual['preview']=png
        actual['alpha_bounds']=list(area)
    return {file:sha(temp/file) for file in files}



def verify_coverage(plan,temp):
    """Count gaps and overlapping selections for a rectangular, opaque partition."""
    from PIL import Image
    c=plan.get('coverage')
    if not c:
        return None
    x0,y0,x1,y1=c['rect']
    size=(x1-x0)*(y1-y0)
    occupied=overlap=0
    lut=bytes([0]+[1]*255)
    for i,layer in enumerate(plan['layers'],1):
        if layer['name'] not in c['layers']:
            continue
        with Image.open(temp/f'part_{i}.png') as im:
            if 'A' in im.getbands():
                # Read alpha only. Each nonzero byte occupies one bit.
                raw=im.getchannel('A').crop((x0,y0,x1,y1)).tobytes()
                bits=int.from_bytes(raw.translate(lut),'little')
            else:
                bits=int.from_bytes(b'\x01'*size,'little')
        overlap |= occupied & bits
        occupied |= bits
    gaps=size-occupied.bit_count()
    doubles=overlap.bit_count()
    need(not (gaps or doubles),f'蒙版分区有 {gaps} 个缺口像素、{doubles} 个重叠像素，请修正选区')
    return dict(pixels=size,gaps=gaps,overlap=doubles)


def operate(app,name,args):
    validate(name,args)
    root=workspace()
    dest=inside(root,args['output'])
    create=name=='studio_ps_compose'
    if create:
        need(not dest.exists(),'输出目录已存在，请另取新名称')
    else:
        need(dest.is_dir(),'工作区没有此任务')
    with tempfile.TemporaryDirectory(prefix='WS_PS_') as work:
        temp=Path(work).resolve()
        if create:
            plan=prepare(root,temp,args)
            metadata=run_js(app,plan,temp,True)
            hashes=verify_output(plan,metadata,temp)
            record={'coverage':verify_coverage(plan,temp),'job':args,'sources':{l['source']:l['sha256'] for l in plan['layers']},
                    'files':hashes,'photoshop':str(app.Version),'readback':metadata}
            dest.mkdir(exist_ok=False)
            for filename in hashes:
                with (temp/filename).open('rb') as src,(dest/filename).open('xb') as target:
                    shutil.copyfileobj(src,target)
                need(sha(dest/filename)==hashes[filename],'写入后摘要不符')
            with (dest/'verification.json').open('x',encoding='utf8') as f:
                json.dump(record,f,ensure_ascii=False,indent=2)
        else:
            manifest=inside(dest,'verification.json')
            need(manifest.stat().st_size<=4*1024*1024,'清单过大')
            record=json.loads(manifest.read_text('utf8'))
            checked=record['job']
            validate('studio_ps_compose',checked)
            need(checked['output']==args['output'],'任务名与清单不符')
            hashes=record['files']
            expected={'project.psd','preview.png'}|{f'part_{i+1}.png' for i in range(len(checked['layers']))}
            need(set(hashes)==expected,'文件清单不完整')
            for file,h in hashes.items():
                need(sha(inside(dest,file))==h,'文件已变更，请另存为新任务 '+file)
            psd=temp/'project.psd'
            shutil.copyfile(inside(dest,'project.psd'),psd)
            need(sha(psd)==hashes['project.psd'],'PSD 副本不一致')
            metadata=run_js(app,{},temp,False)
            expected_meta=record['readback']
            for layer in expected_meta['layers_top_first']:
                layer.pop('preview',None)
                layer.pop('alpha_bounds',None)
            need(metadata==expected_meta,'PS 复开结果与记录不同')
        return dict(verified=True,output=str(dest),coverage=record.get('coverage'),psd_sha256=hashes['project.psd'],**metadata)


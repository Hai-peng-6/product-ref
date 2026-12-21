"""Build a reviewable design brief. Python 3.11+, standard library only."""
import sys,math,json,re,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from intake import draft,FIELDS
import scope,route,check_flow,publish_flow
def require(v,why):
    if not v:raise ValueError(why)
def filled(x):
    return isinstance(x,str) and bool(x.strip())
def strings(xs):
    return isinstance(xs,list) and all(filled(x) for x in xs)
def check(d):
    require(filled(d['原文']) and filled(d['项目']),'缺少原始需求或项目名')
    p=d['参数']
    require(all(k in p for k in FIELDS),'缺少参数项')
    for k,row in p.items():
        val=row['值']
        require(row['状态'] in ['用户明确','资料约束','设计建议','待确认','有冲突','不适用'],k+'的状态不支持')
        if row['状态'] not in ['待确认','有冲突']:
            require(filled(row['依据']) and (filled(val) or isinstance(val,list) and val), k+'缺少参数或依据')
        if row['状态']=='用户明确':
            require(row['依据'] in d['原文'],k+'依据须为用户原文摘录')
        if k=='尺寸' and isinstance(val,list):
            require(len(val) in [2,3] and all(type(v) in [float,int] and math.isfinite(v) and v>0 for v in val),'尺寸用正数毫米数组')
        else:require(isinstance(val,str),k+'应使用字符串')
    require(strings(d['问题']),'问题必须为字符串列表')
    sources={}
    for s in d['来源']:
        key=s['编号']
        require(filled(key) and key not in sources and all(filled(s[k]) for k in ('定位','类型','摘录')),'来源编号重复或缺少出处')
        if s['类型']=='用户描述':require(s['摘录'] in d['原文'],'用户描述必须能在原文中定位')
        sources[key]=s
    elements={}
    for e in d['元素']:
        key=e['编号']
        require(filled(key) and key not in elements and all(filled(e[k]) for k in ('名称','观察','转译','边界')),'元素缺少观察、转译或使用边界')
        require(e['来源'] in sources,'元素缺少可追溯来源')
        require(e['属性'] in ['用户设定','可见特征','已核实','创意假设','待核实'],'不支持元素属性')
        if e['属性']=='已核实':require(sources[e['来源']]['类型'] in ('一手资料','可靠文献'),'已核实文化事实需要可定位的一手资料或文献')
        elements[key]=e
    style=d['风格']
    for k in ('方向','线条','构图','字体'):require(filled(style[k]),'缺少风格控制项 '+k)
    for k in ('保留','禁用','色板'):require(strings(style[k]),k+'应为文字列表')
    require(style['色板'] and all(re.fullmatch(r'#[0-9a-fA-F]{6}',v) for v in style['色板']),'色板使用 #RRGGBB')
    require(not set(style['保留']).intersection(style['禁用']),'同一个元素既保留又禁用')
    paths=d['方案']
    require(type(d['方案数'])==int and d['方案数']>0 and len(paths)==d['方案数'],'方案数量和计划不符')
    ids=set()
    for a in paths:
        require(all(filled(a[k]) for k in ('编号','名称','立意','构图','工艺','取舍','验证')),'方案未填写完整')
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,24}',a['编号']) and a['编号'] not in ids,'方案编号仅用字母数字及短横线或下划线，不能重复')
        ids.add(a['编号'])
        require(strings(a['元素']) and a['元素'] and set(a['元素'])<=elements.keys(),'检查方案元素编号')
        require(all(elements[key]['属性']!='待核实' for key in a['元素']),'不可直接使用待核实元素')
        require(strings(a['用色']) and a['用色'] and set(a['用色'])<=set(style['色板']),'方案超出色板')
        require(strings(a['采用']) and set(style['保留'])<=set(a['采用']),'未保留必选元素')
        used=' '.join([*a['采用'],a['名称'],a['工艺'],a['构图'],a['立意'],*(elements[key]['名称'] for key in a['元素'])])
        for word in style['禁用']:
            require(word.casefold() not in used.casefold(),a['编号']+'方案正向描述命中禁用词 '+word)
    for k in ('构图','立意','名称'):
        require(len(set(re.sub(r'\s','',a[k]) for a in paths))==len(paths),'各方案需要不同的'+k)
    require(d['建议']['编号'] in ids and filled(d['建议']['理由']),'需写明推荐方向及取舍')
def value(v):
    return ' × '.join(f'{n:g}' for n in v)+' mm' if isinstance(v,list) else v or '未给定'
def notes(d,reports=None):
    reports=reports or scope.summaries(d,d.get('选定编号'))
    hints=[]
    for r in reports.values():
        for c in r['参数核对']:
            if c['结果'] in ('冲突','差异','风险','计算值'):
                text=c['结果']+' · '+c['项目']+'　'+c['说明']
                if text not in hints:hints.append(text)
    return hints+['色板仅用于屏幕沟通，生产色以材料、色卡和签样为准。具体清单见资源库比对。']
def handoff(d,chosen=None,scopes=None):
    picked=next((x for x in d['方案'] if x['编号']==chosen),None)
    require(chosen is None or picked,'未找到指定方案')
    scopes=scopes or scope.summaries(d,chosen)
    style=d['风格']
    pending=[k for k,r in d['参数'].items() if r['状态'] in ['待确认','有冲突','设计建议']]
    return {**d,'选定编号':chosen,'阶段':'已选方向，待深化' if chosen else '待选方向','待核参数':pending,'工艺提醒':notes(d,scopes),'制作清单':scopes,
            '创作指令':{a['编号']:'。'.join([d['项目'],d['参数']['产品']['值'] or '产品待定',a['立意'],a['构图'],style['方向'],style['线条'],style['构图'],style['字体'],'用色 '+'、'.join(a['用色']),a['工艺']]+(['必须保留 '+'、'.join(style['保留'])] if style['保留'] else [])+(['避免 '+'、'.join(style['禁用'])] if style['禁用'] else [])) for a in d['方案'] if chosen is None or a is picked}}
def summary(h):
    lines=['# '+h['项目'],h['阶段']+'  '+(h['选定编号'] or ''),'## 用户原文',h['原文'],'## 参数与依据']
    for k,v in h['参数'].items():lines.append(f"- {k} · {value(v['值'])}（{v['状态']}） {v['依据']}")
    lines+=['## 待问']+['- '+v for v in h['问题']]+['## 文化线索']
    for e in h['元素']:lines.append(f"- {e['编号']} {e['名称']}（{e['属性']}，{e['来源']}） {e['观察']} → {e['转译']}。{e['边界']}")
    lines+=['## 统一风格']+['- '+k+' · '+('、'.join(v) if isinstance(v,list) else v) for k,v in h['风格'].items()]
    for a in h['方案']:
        lines+=['## '+a['编号']+'  '+a['名称']]+['- '+k+' · '+('、'.join(v) if isinstance(v,list) else v) for k,v in a.items() if k not in ('编号','名称')]
    lines+=['## 推荐 '+h['建议']['编号'],h['建议']['理由'],'## 工艺复核']+['- '+n for n in h['工艺提醒']]
    lines+=['## 创作指令']+[k+'  '+v for k,v in h['创作指令'].items()]+['## 来源']+[s['编号']+'  '+s['定位']+'  '+s['摘录'] for s in h['来源']]
    return '\n\n'.join(lines)+'\n'
def build(d,out,chosen=None):
    check(d)
    all_scopes=scope.summaries(d)
    if chosen is not None:require(chosen in all_scopes,"无此方案")
    h=handoff(d,chosen,{chosen:all_scopes[chosen]} if chosen else all_scopes)
    text=json.dumps(h,ensure_ascii=False,indent=2,allow_nan=False)
    review=dict(h,全部指令=handoff(d,scopes=all_scopes)['创作指令'],全部清单=all_scopes,分版提醒={k:notes(d,{k:r}) for k,r in all_scopes.items()},总提醒=notes(d,all_scopes))
    data=json.dumps(review,ensure_ascii=True,allow_nan=False)
    page=Path(__file__).with_name('review.html').read_text('utf8').replace('__DATA__',data.replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026'))
    out.mkdir(parents=True,exist_ok=False)
    scope.write_scope(d,h['制作清单'],out)
    (out/'项目.json').write_text(text,'utf8')
    (out/'提案.md').write_text(summary(h),'utf8')
    (out/'评审.html').write_text(page,'utf8')
def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('mode',choices=['clean-cuts','ps-split','cut-dxf','comfy-record','intake','build','select','scope','route','reindex','selfcheck','feedback','publish','vault','checklist','select-tools'])
    cli.add_argument('--input',type=Path)
    cli.add_argument('--out',type=Path)
    cli.add_argument('--id')
    cli.add_argument('--comfy-root',type=Path)
    cli.add_argument('--server',default='')
    cli.add_argument('--index',type=Path)
    cli.add_argument('--proof',type=Path)
    cli.add_argument('--context',type=Path)
    cli.add_argument('--lib',type=Path)
    cli.add_argument('--spec',type=Path)
    cli.add_argument('--deliver',type=Path)
    cli.add_argument('--round',type=int,default=1)
    cli.add_argument('--verdict')
    cli.add_argument('--action')
    cli.add_argument('--stage')
    cli.add_argument('--reason',default='')
    cli.add_argument('--feedback-file',type=Path)
    cli.add_argument('--prev',type=Path)
    cli.add_argument('--pack',action='store_true')
    cli.add_argument('--vault',type=Path)
    cli.add_argument('--project',type=Path)
    cli.add_argument('--selfcheck',type=Path)
    cli.add_argument('--sync-index',type=Path)
    cli.add_argument('--spec-summary',default='')
    cli.add_argument('--query',default='')
    cli.add_argument('--trusted-vault',type=Path)
    cli.add_argument('--tools',default='')
    a=cli.parse_args()
    if a.mode=='vault':
        require(a.vault,'检索资料库需传 --vault')
        hits=publish_flow.query_vault(a.vault,a.query)
        print(json.dumps({'资料库':str(a.vault),'命中数':len(hits),'案例':hits},ensure_ascii=False))
        return
    require(a.out,'当前命令需传 --out')
    if a.mode=='checklist':
        import catalog
        require(a.input,'checklist 需传 --input 清单规格 JSON')
        spec=json.loads(a.input.read_text('utf-8-sig'))
        cl=catalog.build_delivery_checklist(
            spec.get('目标阶段'),spec.get('款号清单',[]),spec.get('清单项',[]),
            include_d13=spec.get('include_d13',True),confirmed=spec.get('confirmed',False))
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open('x',encoding='utf8') as f:
            json.dump(cl,f,ensure_ascii=False,indent=2)
        print(json.dumps({'输出':str(a.out),'独立文件计数':cl['独立文件计数'],'缺失D13款号':cl['缺失D13款号'],'待解释格式项':cl['待解释格式项']},ensure_ascii=False))
        return
    if a.mode=='select-tools':
        import catalog
        require(a.input,'select-tools 需传 --input 已确认交付清单 JSON')
        cl=json.loads(a.input.read_text('utf-8-sig'))
        tools=[t.strip() for t in a.tools.split(',') if t.strip()]
        require(tools,'select-tools 需传 --tools 本机可用制作软件（逗号分隔）')
        res=catalog.select_tools_after_checklist(cl,tools)
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open('x',encoding='utf8') as f:
            json.dump(res,f,ensure_ascii=False,indent=2)
        print(json.dumps({'输出':str(a.out),'状态':res['状态'],'能力缺口':len(res['能力缺口'])},ensure_ascii=False))
        return
    if a.mode=='reindex':
        spec_data=json.loads(a.spec.read_text('utf-8-sig')) if a.spec else None
        res=route.reindex(lib_dir=a.lib or scope.LIB,index_path=a.index,spec_entries=spec_data,out_path=a.out)
        print(json.dumps({'输出':str(a.out),'新增编号':res['新增编号'],'变更记录':res['变更记录']},ensure_ascii=False))
        return
    if a.mode=='comfy-record':
        import production
        require(a.id,'生成 ComfyUI 脱敏运行记录需传 --id <任务号>')
        require(not route._inside(a.out,scope.LIB),'输出须在库外')
        hist_obj=json.loads(a.input.read_text('utf-8-sig')) if a.input else None
        rec_obj=production.build_comfy_record(hist_obj,a.id,comfy_root=a.comfy_root,server_url=a.server or None)
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open('x',encoding='utf8') as f:
            json.dump(rec_obj,f,ensure_ascii=False,indent=2)
        print(str(a.out))
        return
    vault_db=None
    if a.trusted_vault:
        import catalog
        require(a.trusted_vault.is_file(),'外部可信资料索引不存在：'+str(a.trusted_vault))
        vault_db=catalog.vault_to_scope_db(catalog.load_trusted_vault(a.trusted_vault))
    require(a.input,'当前命令需传 --input')
    if a.mode=='clean-cuts':
        import geometry
        require(a.input.suffix.lower()==a.out.suffix.lower()=='.svg' and not route._inside(a.out,scope.LIB),'请指定 SVG 母版及库外新 SVG 文件')
        print('已另存复核稿，移除同组重复轮廓数量',geometry.clean_cuts(a.input,a.out))
        return
    if a.mode=='ps-split':
        import production
        require(not route._inside(a.out,scope.LIB),'输出须在库外')
        production.split_script(a.input,a.out)
        print('请在 Photoshop 文件 > 脚本 > 浏览 中运行，逐件修蒙版与复装，再另存 PSD。')
        return
    if a.mode=='cut-dxf':
        import geometry
        require(a.input.suffix.lower()=='.svg' and a.out.suffix.lower()=='.dxf' and not route._inside(a.out,scope.LIB),'请指定库外新 DXF 文件与 SVG 母版')
        require(check_flow.inspect_svg(a.input)['状态']!='不通过','SVG 预检不通过')
        geometry.export_dxf(a.input,a.out)
        require(not geometry.mismatch(a.input,a.out),'未通过回读比对')
        print('已导出复核用 DXF，曲线为采样折线，须工厂确认加工精度 '+str(a.out))
        return
    src=a.input.read_text('utf-8-sig')
    idx=route.load_index(a.index) if a.index else None
    if a.mode=='publish':
        require(a.vault,'输出并注入资料库需传 --vault')
        fb_data=json.loads(src)
        proj_data=json.loads(a.project.read_text('utf-8-sig')) if a.project else None
        sc_data=json.loads(a.selfcheck.read_text('utf-8-sig')) if a.selfcheck else None
        rec=publish_flow.publish_and_inject(
            fb_data,out_dir=a.out,vault_dir=a.vault,project_data=proj_data,selfcheck_data=sc_data,
            deliver_dir=a.deliver,sync_index_out=a.sync_index,sync_index_base=a.index,spec_summary=a.spec_summary,
        )
        print(json.dumps({'输出':str(a.out),'案例编号':rec['资料库注入']['案例编号'],'归档目录':rec['资料库注入']['归档目录'],'同步规范编号':rec['资料库注入']['同步规范编号']},ensure_ascii=False))
        return
    if a.mode=='scope':
        plan=json.loads(src)
        reports=scope.summaries(plan,a.id or plan.get('选定编号'),custom_index=idx)
        a.out.mkdir(parents=True,exist_ok=False)
        scope.write_scope(plan,reports,a.out)
    elif a.mode=='route':
        plan=json.loads(src)
        ctx=json.loads(a.context.read_text('utf-8-sig')) if a.context else None
        res=route.plan_route(plan,chosen=a.id,custom_index=idx,context=ctx,db=vault_db)
        route.write_route(res,a.out)
    elif a.mode=='selfcheck':
        plan=json.loads(src)
        ctx=json.loads(a.context.read_text('utf-8-sig')) if a.context else None
        round_no=a.round
        if a.prev:
            prev_data=json.loads(a.prev.read_text('utf-8-sig'))
            round_no=int(prev_data.get('重新定位',{}).get('下一检查轮次') or (int(prev_data.get('检查轮次',1))+1))
        rep=check_flow.self_check(plan,chosen=a.id,custom_index=idx,context=ctx,deliver_dir=a.deliver,round_no=round_no,proof=a.proof,db=vault_db)
        if a.prev:
            rep['历史记录']=json.loads(a.prev.read_text('utf-8-sig')).get('历史记录',[])
        check_flow.write_selfcheck(rep,a.out)
    elif a.mode=='feedback':
        if a.out.exists():raise FileExistsError('输出目录已存在：'+str(a.out))
        rep=json.loads(src)
        fb=json.loads(a.feedback_file.read_text('utf-8-sig')) if a.feedback_file else {}
        verdict=a.verdict or fb.get('结论')
        action=a.action or fb.get('处理方式')
        stage=a.stage or fb.get('重新定位')
        reason=a.reason or fb.get('意见','')
        require(verdict,'用户检查反馈需传 --verdict（通过 / 不通过）或在 --feedback-file 中提供「结论」')
        hist=json.loads(a.prev.read_text('utf-8-sig')).get('历史记录',[]) if a.prev else rep.get('历史记录',[])
        res=check_flow.handle_user_check(rep,verdict=verdict,action=action,target_stage=stage,reason=reason,pack=a.pack,out_dir=a.out,history=hist)
        check_flow.write_feedback(res,a.out)
    elif a.mode=='intake':
        obj=draft(src)
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open('x',encoding='utf8') as f:json.dump(obj,f,ensure_ascii=False,indent=2)
    else:
        if a.mode=='select':require(a.id,'选择方案需传 --id')
        plan=json.loads(src)
        build(plan,a.out,a.id if a.mode=='select' else plan.get('选定编号'))
    print(str(a.out))
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,TypeError,KeyError,IndexError) as exc:sys.exit('未完成，请检查输入及输出位置：'+str(exc))


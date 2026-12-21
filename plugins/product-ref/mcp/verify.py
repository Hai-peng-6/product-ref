"""Exercise the stdio transport, not a direct import of the server."""
from pathlib import Path
import json,os,subprocess,sys,argparse,time
cli=argparse.ArgumentParser()
cli.add_argument('config',type=Path)
cli.add_argument('--connect',choices=['Blender','PowerPoint','CorelDRAW','Illustrator','Photoshop','all'])
cli.add_argument('--report',type=Path)
cli.add_argument('--hold',type=int,default=0,help='recheck at up to 10-second intervals for this many seconds')
a=cli.parse_args()
if not 0<=a.hold<=600 or a.hold and not a.connect:
    cli.error('--hold requires --connect and 0 to 600 seconds')
cfg=json.loads(a.config.read_text('utf-8-sig'))['mcpServers']['product-ref']
if Path(cfg['command']).resolve()!=Path(sys.executable).resolve() or len(cfg['args'])!=3 or cfg['args'][:2]!=['-I','-B'] or Path(cfg['args'][2]).resolve()!=Path(__file__).resolve().with_name('server.py').resolve():raise ValueError('verify with the installation matching this config')
p=subprocess.Popen([cfg['command'],*cfg['args']],stdin=subprocess.PIPE,stdout=subprocess.PIPE,env={**os.environ,**cfg.get('env',{})})
seq=0
def request(method,params=None,notify=False,negative=False):
    global seq
    seq+=1
    msg={'jsonrpc':'2.0','method':method,'params':params or {}}
    if not notify:msg['id']=seq
    p.stdin.write(json.dumps(msg).encode()+b'\n');p.stdin.flush()
    if notify:return
    line=p.stdout.readline()
    if not line:raise RuntimeError('server closed')
    ans=json.loads(line)
    assert ans['id']==seq and ans['jsonrpc']=='2.0'
    if negative:
        assert ans['error']['code']==-32602
        return
    return ans['result']
def invoke(name,**kwargs):
    return json.loads(request('tools/call',dict(name=name,arguments=kwargs))['content'][0]['text'])
try:
    init=request('initialize',dict(protocolVersion='2025-11-25',capabilities={},clientInfo={'name':'ws-test','version':'1'}))
    request('notifications/initialized',notify=True)
    names=[t['name'] for t in request('tools/list')['tools']]
    assert set(names)=={'studio_status','studio_connect','studio_document','studio_ps_compose','studio_ps_inspect','studio_ai_compose','studio_ai_inspect','studio_cdr_compose','studio_cdr_inspect'}
    request('tools/call',{'name':'studio_connect','arguments':{'app':'Unknown'}},negative=True)
    request('tools/call',{'name':'studio_connect','arguments':{'app':'Blender','script':'1'}},negative=True)
    status=invoke('studio_status')['apps']
    assert len(status)==5
    report={'server':init['serverInfo'],'tools':names,'initial':status,'tests':[]}
    if a.connect:
        for name in (['Blender','PowerPoint','Photoshop','Illustrator','CorelDRAW'] if a.connect=='all' else [a.connect]):
            r=invoke('studio_connect',app=name)
            if r['state']=='connected':
                active=invoke('studio_document',app=name)
                r['metadata']=active['state']
                if active['state']=='connected':
                    info=active.get('active',{})
                    r['count']=info.get('objects' if name=='Blender' else 'documents')
                else:r['metadata_error']=active.get('detail')
            print(json.dumps(r,ensure_ascii=True),flush=True)
            report['tests'].append(r)
    else:print(json.dumps(report,ensure_ascii=True))
    report['rechecks']=[]
    if a.hold:
        start=time.monotonic()
        while time.monotonic()-start<a.hold:
            time.sleep(max(0,min(10,a.hold-(time.monotonic()-start))))
            check={'elapsed_s':round(time.monotonic()-start,1),'apps':[]}
            for original in report['tests']:
                value=invoke('studio_document',app=original['app'])
                active=value.pop('active',{})
                value['count']=active.get('objects' if value['app']=='Blender' else 'documents')
                check['apps'].append(value)
            report['rechecks'].append(check)
            print(check['elapsed_s'], {a['app']:a['state'] for a in check['apps']},flush=True)
    assert request('ping')=={}
    if a.report:a.report.write_text(json.dumps(report,indent=2,ensure_ascii=False),'utf8')
finally:
    p.stdin.close()
    p.wait(timeout=20)
if any(t['state']!='connected' or t.get('metadata')!='connected' or t.get('count') is None for t in report['tests']):sys.exit(2)
if any(t['state']!='connected' or t.get('count') is None for r in report['rechecks'] for t in r['apps']):sys.exit(2)

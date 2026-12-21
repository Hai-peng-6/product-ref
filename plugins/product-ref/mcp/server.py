"""Product Ref local MCP, JSON-RPC over stdio. No network listener."""
import time,json,subprocess as sp,sys,os,threading,queue
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
HERE=Path(__file__).resolve().parent
APPS=('Blender','CorelDRAW','Photoshop','Illustrator','PowerPoint')
VERSION='0.8.6'
sys.path.insert(0,str(HERE))
import photoshop,illustrator,cdr
PROTOCOLS=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
def schema(props,required=()):
    return {'type':'object','properties':props,'required':list(required),'additionalProperties':False}
APP={'type':'string','enum':list(APPS)}
TOOLS=[
    dict(name='studio_status',description='Inspect the five local adapters. Attach to running COM sessions when possible. Never launch a design application.',inputSchema=schema({}),annotations={'readOnlyHint':True}),
    dict(name='studio_connect',description='Check version and document count, reconnect on transient failure. Attach first and start only if needed. Blender uses its own factory-startup background scene, never the user GUI. Does not change files.',inputSchema=schema({'app':APP},['app']),annotations={'destructiveHint':False,'openWorldHint':False}),
    dict(name='studio_document',description='Read metadata only for the specified connected application or existing COM session, including active document name and counts. For Blender this is only the isolated background scene.',inputSchema=schema({'app':APP},['app']),annotations={'readOnlyHint':True})]
TOOLS.extend(photoshop.TOOLS+illustrator.TOOLS+cdr.TOOLS)

def collect(stream,q):
    try:
        for line in stream:
            if line.startswith(b'WS_REPLY '):
                q.put(json.loads(line[9:]))
    finally:
        stream.close()
        q.put(None)
DISCONNECTED = {'0x800706BA','0x800706BE','0x80010108','0x800401FD','0x80010007','0x80010012'}
BUSY = {'0x80010001','0x8001010A','0x8001010B'}


def category(result):
    code=result.get('hresult')
    if code in DISCONNECTED or result.get('error')=='worker_lost':
        return 'disconnected'
    if code in BUSY:
        return 'busy'
    if code=='0x80070005' or result.get('error')=='PermissionError':
        return 'access_denied'
    if code=='0x80040112':
        return 'license_required'
    if result['state']=='missing' or code in ('0x80040154','0x800401F3'):
        return 'missing'
    if result['state']=='timeout':
        return 'timeout'
    if code=='0x80080005' or result.get('detail')=='desktop_exited_before_ready':
        return 'startup_failed'
    return result['state']


HINTS = {
    'missing':'请检查应用安装路径及 COM 注册，Blender 请检查 WENCHUANG_BLENDER。',
    'access_denied':'请核对当前 Windows 用户和桌面权限。未提升权限或修改系统设置。',
    'license_required':'应用报告许可不可用，请在厂商界面核验账号及授权。',
    'timeout':'软件未及时响应。请查看启动进度、登录、许可或弹窗，保留未保存文档。',
    'busy':'应用正忙或有模态窗口。请完成当前操作后再连接。',
    'startup_failed':'软件未完成启动，请检查应用的启动、登录或许可提示。',
    'disconnected':'应用会话已失效。请使用 studio_connect 重新连接并重新核对目标文档。',
    'unavailable':'请检查应用窗口与错误详情。未关闭桌面程序或改动文档。'
}


class Adapter:
    def __init__(self,name):
        self.name=name
        self.proc=None
        self.lock=threading.Lock()
        self.generation=0
        self.uncertain_writes={}

    def call(self,op):
        if op not in ('probe','document','connect'):
            raise ValueError('unsupported operation')
        with self.lock:
            return self.health(op)

    def photoshop_job(self,name,args):
        return self.desktop_job(photoshop,'Photoshop',name,args)

    def desktop_job(self,driver,app_name,name,args):
        driver.validate(name,args)
        is_write=name.endswith('_compose')
        output_key=str(args.get('output','')) if isinstance(args,dict) else ''
        with self.lock:
            if self.name!=app_name or not self.proc or self.proc.poll() is not None:
                return dict(app=self.name,state='offline',hint='请先调用 studio_connect 连接 '+app_name)
            if is_write and output_key and output_key in self.uncertain_writes:
                prev=self.uncertain_writes[output_key]
                return dict(
                    app=self.name,
                    state='rejected',
                    error='uncertain_write_pending_reopen',
                    replayed=False,
                    requires_reopen_check=True,
                    previous_state=prev.get('state'),
                    detail=f'输出 {output_key} 上次写操作状态不明（{prev.get("state")}），须先复开检查后再决定下一步。',
                    hint='请先调用对应的 inspect 工具复开核对输出目录和 '+app_name+' 窗口，禁止自动重放写操作。',
                )
            # One execution only. Do not route write requests through the recovery loop.
            data=json.dumps([name,args],ensure_ascii=True,allow_nan=False,separators=(',',':'))
            if len(data)>1000000:
                raise ValueError('工作单过大')
            result=self.once(app_name.lower()+' '+data,48)
            result['replayed']=False
            if result['state']!='connected':
                if is_write and output_key:
                    self.uncertain_writes[output_key]={'tool':name,'state':result['state']}
                    result['requires_reopen_check']=True
                result['hint']='请先检查输出目录和 '+app_name+' 窗口，禁止自动重放写操作。'
            elif not is_write and output_key and output_key in self.uncertain_writes:
                self.uncertain_writes.pop(output_key,None)
            return result

    def health(self,op):
        # Only an explicit connect may start a desktop application. A reconnect after
        # an uncertain startup must strictly attach, never duplicate a launch.
        was_live=self.proc is not None
        if was_live and self.proc.poll() is not None:
            self.stop()
            lost=True
        else:
            lost=False
        started=time.monotonic()
        connect_wait=78 if self.name=='CorelDRAW' else 44
        total_budget=92 if self.name=='CorelDRAW' else 54
        result=self.once(op,connect_wait if op=='connect' else 7)
        reason=category(result)
        events=[]
        if lost:
            events.append('worker_exited')
        if reason in ('disconnected','busy','startup_failed','timeout') and self.name!='Blender':
            events.append(reason)
            time.sleep(.6)
            next_op=op
            if op=='connect' and not (was_live and not lost and reason=='disconnected'):
                next_op='validate'
            remaining=total_budget-(time.monotonic()-started)
            if remaining>0.5:
                retry_wait=connect_wait if next_op=='connect' else (12 if self.name=='CorelDRAW' else 6)
                retry=self.once(next_op,min(remaining,retry_wait))
                if retry['state']=='connected':
                    result=retry
                else:
                    result['retry_state']=retry['state']
                    if retry.get('hresult'):
                        result['retry_hresult']=retry['hresult']
                    if category(retry) in ('license_required','access_denied','missing'):
                        result=retry
        elif self.name=='Blender' and reason=='disconnected' and op=='connect' and was_live:
            events.append(reason)
            result=self.once('connect',8)
        if events:
            result['events']=events
            result['recovered']=result['state']=='connected'
        if result['state']=='connected':
            result['session']=self.generation
        elif result['state']!='idle':
            result['category']=category(result)
            result['hint']=HINTS.get(result['category'],HINTS['unavailable'])
        elif lost:
            result['hint']=HINTS['disconnected']
        result['elapsed_ms']=round(1000*(time.monotonic()-started))
        return result

    def stop(self):
        p=self.proc
        self.proc=None
        if p:
            try:
                p.stdin.close()
                p.wait(timeout=2)
            except (OSError,sp.TimeoutExpired):
                if p.poll() is None:p.kill()
            finally:
                try:p.wait(timeout=2)
                except sp.TimeoutExpired:pass
    def once(self,op,timeout):
        try:
            if self.proc and self.proc.poll() is not None:self.stop()
            if self.name=='Blender':
                exe=os.environ.get('WENCHUANG_BLENDER','')
                if not exe or Path(exe).name.lower()!='blender.exe' or not Path(exe).is_file():
                    return dict(app=self.name,state='missing',reason='run registration again after installing Blender')
                if not self.proc and op!='connect':
                    return dict(app=self.name,state='idle',reason='background session not started')
                cmd=[exe,'--background','--factory-startup','--disable-autoexec','--python-exit-code','1','--python',str(HERE/'worker.py'),'--','Blender']
            else:
                cmd=[sys.executable,'-I','-B',str(HERE/'worker.py'),self.name]
            if not self.proc:
                self.q=queue.Queue()
                self.proc=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
                self.generation+=1
                threading.Thread(target=collect,args=(self.proc.stdout,self.q),daemon=True).start()
            self.proc.stdin.write(op.encode('ascii')+b'\n')
            self.proc.stdin.flush()
            result=self.q.get(timeout=timeout)
            if result is None:raise RuntimeError('worker exited')
            if result['state'] not in ('connected','rejected'):self.stop()
            return result
        except (OSError,RuntimeError,queue.Empty) as e:
            self.stop()
            return dict(app=self.name,state='timeout' if isinstance(e,queue.Empty) else 'unavailable',error='worker_timeout' if isinstance(e,queue.Empty) else 'worker_lost',detail=str(e) or 'Check application startup, license or modal windows')
adapters={n:Adapter(n) for n in APPS}
def call(name,args):
    if not isinstance(args,dict):raise ValueError('expected object')
    if name in ('studio_ai_compose','studio_ai_inspect'):
        return adapters['Illustrator'].desktop_job(illustrator,'Illustrator',name,args)
    if name in ('studio_cdr_compose','studio_cdr_inspect'):
        return adapters['CorelDRAW'].desktop_job(cdr,'CorelDRAW',name,args)
    if name in ('studio_ps_compose','studio_ps_inspect'):
        return adapters['Photoshop'].photoshop_job(name,args)
    if name=='studio_status' and not args:
        with ThreadPoolExecutor(max_workers=len(APPS)) as pool:
            return {'apps':list(pool.map(lambda a:a.call('probe'),adapters.values()))}
    if name not in ('studio_connect','studio_document') or set(args)!={'app'} or args['app'] not in APPS:raise ValueError('unsupported tool or arguments')
    return adapters[args['app']].call('connect' if name=='studio_connect' else 'document')
def respond(msg,session):
    def err(code,why):return {'jsonrpc':'2.0','id':rid,'error':{'code':code,'message':why}}
    rid=msg.get('id') if isinstance(msg,dict) else None
    if not isinstance(msg,dict) or msg.get('jsonrpc')!='2.0' or not isinstance(msg.get('method'),str):return err(-32600,'invalid request')
    method=msg['method']
    if 'id' not in msg:
        if method=='notifications/initialized' and session.get('negotiated'):session['ready']=True
        return
    p=msg.get('params',{})
    if not isinstance(p,dict):return err(-32602,'parameters must be an object')
    if method=='initialize':
        v=p.get('protocolVersion')
        session['negotiated']=True
        result=dict(protocolVersion=v if v in PROTOCOLS else PROTOCOLS[0],capabilities={'tools':{'listChanged':False}},serverInfo={'name':'product-ref','version':VERSION})
    elif method=='ping':result={}
    elif not session.get('ready'):return err(-32002,'initialize first')
    elif method=='tools/list':result={'tools':TOOLS}
    elif method=='tools/call':
        try:payload=call(p.get('name'),p.get('arguments',{}))
        except ValueError as e:return err(-32602,str(e))
        result={'content':[{'type':'text','text':json.dumps(payload,ensure_ascii=False)}],
                'isError':payload.get('state','connected')!='connected'}
    else:return err(-32601,'method not found')
    return dict(jsonrpc='2.0',id=rid,result=result)
def serve():
    session={}
    try:
        for line in sys.stdin.buffer:
            try:response=respond(json.loads(line),session)
            except (UnicodeDecodeError,json.JSONDecodeError):response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'parse error'}}
            except Exception as e:response={'jsonrpc':'2.0','id':None,'error':{'code':-32603,'message':type(e).__name__}}
            if response is not None:
                sys.stdout.buffer.write(json.dumps(response,ensure_ascii=True).encode('ascii')+b'\n')
                sys.stdout.buffer.flush()
    finally:
        for a in adapters.values():a.stop()
if __name__=='__main__':serve()

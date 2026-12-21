"""Private stdio worker. Only inspect running sessions or start explicitly requested apps."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

EXES = {'Photoshop':'Photoshop.exe','Illustrator':'Illustrator.exe',
        'PowerPoint':'POWERPNT.EXE','CorelDRAW':'CorelDRW.exe'}
APP = sys.argv[-1]
app = None
mode = None
desktop = None
BUSY = {0x80010001, 0x8001010A, 0x8001010B}


def running():
    """Only check the user's current interactive session. Fail closed if unavailable."""
    import win32ts
    session = win32ts.ProcessIdToSessionId(os.getpid())
    target = EXES[APP].casefold()
    return any(sid == session and str(name).casefold() == target
               for sid, pid, name, _ in win32ts.WTSEnumerateProcesses(None, 1, 0))


def adobe_path(raw, expected):
    # Accept only a registered absolute executable, never forward switches or invoke a shell.
    match = re.fullmatch(r'\s*(?:"([^"]+\.exe)"|([^"]+\.exe))(?:\s+[/\-]automation)?\s*',raw,re.I)
    if not match:
        return None
    path = Path(match[1] or match[2])
    if (not path.is_absolute() or len(path.drive)!=2 or path.name.casefold()!=expected.casefold()
            or not path.is_file()):
        return None
    return path


def active_object(clsid):
    import pythoncom as com
    try:
        return com.GetActiveObject(clsid).QueryInterface(com.IID_IDispatch)
    except com.com_error as exc:
        if exc.hresult & 0xffffffff != 0x800401E3:
            raise
        return None


def wait_ready(clsid, seconds, child=None):
    end = time.monotonic()+seconds
    while True:
        try:
            obj = active_object(clsid)
            if obj is not None:
                return obj
        except Exception as exc:
            if (getattr(exc,'hresult',0) or 0) & 0xffffffff not in BUSY:
                raise
        if child and child.poll() is not None and not running():
            raise RuntimeError('desktop_exited_before_ready')
        if time.monotonic()>=end:
            raise TimeoutError('desktop_not_ready')
        time.sleep(.4)


def start_or_attach(clsid):
    """Serialize explicit starts across clients. Never close an application."""
    import pythoncom as com
    import win32event, winreg
    global desktop
    mutex=win32event.CreateMutex(None, False, 'Local\\WenchuangStudio_'+APP)
    result=win32event.WaitForSingleObject(mutex, 2500)
    if result not in (0,128):
        raise TimeoutError('another_client_connecting')
    try:
        obj=active_object(clsid)
        if obj is not None:
            return obj,'attached'
        # CorelDRAW 27 can expose its class factory while absent from the ROT.
        # COM activation is only allowed during an explicit connect.
        if APP!='CorelDRAW' and running():
            return wait_ready(clsid,12),'attached'
        if APP in ('Photoshop','Illustrator'):
            raw=winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,'CLSID\\'+str(clsid)+'\\LocalServer32')
            path=adobe_path(raw,EXES[APP])
            if path is None:
                raise FileNotFoundError('invalid_registered_executable')
            startup=subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            desktop=subprocess.Popen([str(path)],cwd=path.parent,stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                     startupinfo=startup)
            return wait_ready(clsid,36,desktop),'started-attached'
        return com.CoCreateInstance(clsid,None,com.CLSCTX_LOCAL_SERVER,com.IID_IDispatch),'automation'
    finally:
        win32event.ReleaseMutex(mutex)


def _resolve_clsid(app_name):
    import winreg,pywintypes
    candidates=[app_name+r'.Application']
    try:
        cur=winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,app_name+r'.Application\CurVer').strip()
        if cur and cur not in candidates:
            candidates.append(cur)
    except OSError:
        pass
    if app_name=='CorelDRAW':
        for ver in (27,26,25,24,23,22,21,20):
            cand=f'CorelDRAW.Application.{ver}'
            if cand not in candidates:
                candidates.append(cand)
    last_err=None
    for progid in candidates:
        try:
            return pywintypes.IID(winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,progid+r'\CLSID'))
        except OSError as exc:
            last_err=exc
    raise last_err or FileNotFoundError(app_name+'.Application\\CLSID')


def attach(launch,allow_running_com=False):
    global app,mode
    if APP=='Blender':
        import bpy
        mode='background'
        return {'version':bpy.app.version_string, 'objects':len(bpy.context.scene.objects)}
    from win32com.client import dynamic
    if app is None:
        clsid=_resolve_clsid(APP)
        obj=active_object(clsid)
        mode='attached'
        if obj is None:
            if launch:
                obj,mode=start_or_attach(clsid)
            elif allow_running_com and APP=='CorelDRAW' and running():
                # OEM CorelDRAW may omit ROT registration even after startup completes;
                # only attach via COM factory during validate when CorelDRW.exe is already running.
                obj,mode=start_or_attach(clsid)
            else:
                return None
        app=dynamic.Dispatch(obj)
    version=str(app.Version)
    if not version:
        raise RuntimeError('Version unavailable')
    return {'version':version}


def current():
    if APP=='Blender':
        import bpy
        sc=bpy.context.scene
        return dict(scene=sc.name,objects=len(sc.objects),meshes=sum(o.type=='MESH' for o in sc.objects),
                    unit=sc.unit_settings.system,scale=sc.unit_settings.scale_length,
                    resolution=[sc.render.resolution_x,sc.render.resolution_y])
    ppt=APP=='PowerPoint'
    docs=app.Presentations if ppt else app.Documents
    info={'documents':int(docs.Count)}
    if not info['documents']:return info
    doc=app.ActivePresentation if ppt else app.ActiveDocument
    info['name']=str(doc.Name)
    if ppt:
        info.update(slides=int(doc.Slides.Count),width_pt=float(doc.PageSetup.SlideWidth),height_pt=float(doc.PageSetup.SlideHeight))
    elif APP=='CorelDRAW':
        info.update(pages=int(doc.Pages.Count),width=float(doc.ActivePage.SizeWidth),
                    height=float(doc.ActivePage.SizeHeight),unit_code=int(doc.Unit))
    elif APP=='Illustrator':
        info.update(artboards=int(doc.Artboards.Count),layers=int(doc.Layers.Count),color_mode_code=int(doc.DocumentColorSpace))
    elif APP=='Photoshop':
        info.update(layers=int(doc.Layers.Count),resolution=float(doc.Resolution),color_mode_code=int(doc.Mode))
    return info


def run(op):
    global app
    if op not in ('probe','document','connect','validate'):
        raise ValueError('unsupported operation')
    try:
        ver=attach(op=='connect',op=='validate')
        if ver is None:
            return dict(app=APP,state='idle',reason='no_active_COM_object')
        result=dict(app=APP,state='connected',mode=mode,**ver)
        if op=='document':
            result['active']=current()
        elif op in ('connect','validate'):
            if APP=='Blender':
                result['count']=current()['objects']
            else:
                docs=app.Presentations if APP=='PowerPoint' else app.Documents
                result['count']=int(docs.Count)
        return result
    except Exception as exc:
        hr=getattr(exc,'hresult',None)
        state='timeout' if isinstance(exc,TimeoutError) else 'missing' if isinstance(exc,FileNotFoundError) else 'unavailable'
        result=dict(app=APP,state=state,error=type(exc).__name__,detail=str(exc)[:300])
        if hr is not None:
            result['hresult']=f'0x{hr & 0xffffffff:08X}'
        app=None
        return result


def desktop_job(raw):
    try:
        if APP not in ('Photoshop','Illustrator','CorelDRAW') or app is None or len(raw)>1000000:
            raise ValueError(APP+' 未连接或请求过大')
        if APP=='Illustrator':
            import illustrator as driver
        elif APP=='CorelDRAW':
            import cdr as driver
        else:
            import photoshop as driver
        name,args=json.loads(raw)
        data=driver.operate(app,name,args)
        return dict(app=APP,state='connected',**data)
    except Exception as exc:
        hr=getattr(exc,'hresult',None)
        result=dict(app=APP,state='rejected',error=type(exc).__name__,detail=str(exc)[:550])
        if hr is not None:
            result['hresult']=f'0x{hr & 0xffffffff:08X}'
        return result


if __name__=='__main__':
    if APP in ('Photoshop','Illustrator','CorelDRAW'):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
    for line in sys.stdin.buffer:
        op=line.strip()
        if APP in ('Photoshop','Illustrator','CorelDRAW') and op.startswith(APP.lower().encode() + b' '):
            result=desktop_job(op.partition(b' ')[2])
        elif op in (b'connect',b'probe',b'document',b'validate'):
            result=run(op.decode('ascii'))
        else:
            break
        print('WS_REPLY '+json.dumps(result,ensure_ascii=True),flush=True)
    app=None

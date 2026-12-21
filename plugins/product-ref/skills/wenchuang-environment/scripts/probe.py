"""Isolated, offline imports and in-memory PDF round trip."""
import sys,json,struct,platform,io
from pathlib import Path
from importlib.metadata import version
from importlib import import_module
info={"python":sys.version.split()[0],"executable":sys.executable,"arch":platform.machine(),
      "base":sys.base_prefix,"private":sys.prefix!=sys.base_prefix,"errors":[],
      "compatible":(3,11)<=sys.version_info[:2]<=(3,14) and struct.calcsize('P')==8}
try:
    import tkinter,venv,ensurepip
    info["tcl"]=tkinter.Tcl().eval("info patchlevel")
except Exception as exc:
    info['compatible']=False
    info['errors'].append(str(exc))
if len(sys.argv)>1:
    info['packages']={}
    try:
        import pip
        info['pip']=pip.__version__
    except Exception as exc:
        info['errors'].append(str(exc))
    for line in Path(__file__).with_name('requirements.txt').read_text('utf8').splitlines():
        pkg,expected=line.split('==')
        try:
            mod=import_module({'pywin32':'win32com.client','Pillow':'PIL','charset-normalizer':'charset_normalizer'}.get(pkg,pkg))
            actual=version(pkg)
            info['packages'][pkg]=actual
            if actual!=expected:info['errors'].append(f'{pkg} {actual} != {expected}')
        except Exception as exc: info['errors'].append(f'{pkg}: {exc}')
    if not info['errors']:
        try:
            from reportlab.pdfgen.canvas import Canvas
            from pypdf import PdfReader
            from PIL import Image
            buf=io.BytesIO()
            c=Canvas(buf,pagesize=(100,150))
            c.setFillColorCMYK(0,0,0,1)
            c.rect(5,5,90,140,fill=1)
            c.save()
            if PdfReader(buf).pages[0].mediabox.width!=100:raise ValueError('PDF width')
            Image.new('CMYK',(2,2)).convert('RGB')
            info['pdf_test']='ok'
        except Exception as exc:info['errors'].append(str(exc))
print(json.dumps(info,ensure_ascii=True))


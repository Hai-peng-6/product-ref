"""Typed CorelDRAW jobs: millimetre die-cut, process layers and CDR compatibility, in a dedicated workspace.

Coordinates in the work order use a top-left origin, x to the right and y downward, in mm
(same convention as the Illustrator tool). CorelDRAW stores shapes y-up, so every coordinate
is converted with Page.LeftX / Page.TopY when writing and read back with the same formula.

Never touches the user's documents: every job creates or reopens its own file. Writing needs
an explicit studio_connect first; a failed write is never replayed.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import zipfile

import pythoncom
import pywintypes
import winreg
from win32com.client import Dispatch, gencache

from photoshop import component, need, inside, sha

HERE = Path(__file__).resolve().parent
if not (HERE / 'geometry.py').is_file():
    sys.path.insert(0, str(HERE.parent / 'skills/wenchuang-design/scripts'))
import geometry

DEFAULT_PROGID = 'CorelDRAW.Application'


def _resolve_progid():
    """Resolve registered CorelDRAW versioned ProgID dynamically (e.g. .26, .27) instead of hardcoding .27."""
    try:
        cur = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, DEFAULT_PROGID + r'\CurVer').strip()
        if cur:
            winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, cur + r'\CLSID')
            return cur
    except OSError:
        pass
    for ver in (27, 26, 25, 24, 23, 22, 21, 20):
        candidate = f'{DEFAULT_PROGID}.{ver}'
        try:
            winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, candidate + r'\CLSID')
            return candidate
        except OSError:
            continue
    return DEFAULT_PROGID


PROGID = _resolve_progid()
UNIT_MM = 3
FILES = ('master.cdr', 'verification.json')
NUMBER = {'type': 'number'}
STRING = {'type': 'string', 'minLength': 1, 'maxLength': 96}


def array(item, lo, hi):
    return {'type': 'array', 'minItems': lo, 'maxItems': hi, 'items': item}


CMYK = array(NUMBER, 4, 4)
BASE = {'kind': {'enum': ['rect', 'ellipse', 'path'], 'type': 'string'},
        'box': array(NUMBER, 4, 4), 'nodes': array(array(NUMBER, 2, 2), 2, 512),
        'closed': {'type': 'boolean'}}
ITEM = {'type': 'object', 'additionalProperties': False,
        'required': ['kind', 'name'],
        'properties': {**BASE, 'name': STRING, 'fill': CMYK, 'stroke': CMYK, 'mm': NUMBER}}
LAYER = {'type': 'object', 'additionalProperties': False, 'required': ['name', 'items'],
         'properties': {'name': STRING, 'items': array(ITEM, 1, 500)}}
COMPOSE = {'type': 'object', 'additionalProperties': False,
           'required': ['output', 'width_mm', 'height_mm', 'layers'],
           'properties': {'output': STRING, 'width_mm': NUMBER, 'height_mm': NUMBER,
                          'bleed_mm': NUMBER,
                          'version': {'type': 'integer', 'enum': [0, 15, 20, 21, 24]},
                          'layers': array(LAYER, 1, 30)}}
INSPECT = {'type': 'object', 'additionalProperties': False,
           'required': ['output'], 'properties': {'output': STRING}}
TOOLS = [
    dict(name='studio_cdr_compose',
         description='New CorelDRAW document in mm. Layers back to front. Rect/ellipse box=[x,y,w,h]; path nodes=[[x,y],...]. CMYK fill/stroke, stroke mm. Save master CDR and an optional compatible version, then reopen and verify. Never overwrites or touches open user documents.',
         inputSchema=COMPOSE,
         annotations={'destructiveHint': False, 'openWorldHint': False, 'idempotentHint': False}),
    dict(name='studio_cdr_inspect',
         description='Reopen a CorelDRAW job copy, compare SHA-256, page size, layers, shapes, page-relative geometry and CMYK. Connect CorelDRAW first.',
         inputSchema=INSPECT,
         annotations={'readOnlyHint': True, 'openWorldHint': False}),
]


def workspace():
    path = os.getenv('WENCHUANG_CDR_ROOT')
    cfg = HERE / 'cdr_workspace.json'
    if not path and cfg.is_file():
        path = json.loads(cfg.read_text('utf-8-sig'))['root']
    need(path, '请先配置 -CorelDRAWRoot')
    p = Path(path)
    need(p.is_absolute() and p.is_dir() and not str(p).startswith('\\\\'), '须使用本地专用工作区')
    p = p.resolve()
    need(p != p.parent and '设计资源库' not in p.parts and not HERE.is_relative_to(p), '须使用独立工作区')
    return p


def number(n, lo, hi):
    need(type(n) in (int, float) and math.isfinite(n) and lo <= n <= hi, '尺寸、坐标或色值越界')
    return n


def sequence(a, lo, hi):
    need(type(a) is list and lo <= len(a) <= hi, '列表长度不合法')
    return a


def keys(d, req, opt=()):
    need(type(d) is dict and set(req) <= d.keys() <= set(req) | set(opt), '工作单字段缺失或未获支持')
    return d


def cut(name):
    return name.upper().startswith(('CUT', '刀线', '刀版'))


def shape(p, closed=False, cut_layer=False):
    need(type(p) is dict, '图元无效')
    kind = p.get('kind')
    if kind in ('rect', 'ellipse'):
        keys(p, ['kind', 'box'])
        x, y, w, h = sequence(p['box'], 4, 4)
        for v in (x, y):
            number(v, -3000, 3000)
        for v in (w, h):
            number(v, 0.01, 3000)
    else:
        need(kind == 'path', '图元类型无效')
        keys(p, ['kind', 'nodes', 'closed'])
        need(type(p['closed']) is bool and (not closed or p['closed']), '刀线必须闭合')
        nodes = sequence(p['nodes'], 3 if p['closed'] else 2, 512)
        for n in nodes:
            need(len(sequence(n, 2, 2)) == 2, '节点须为 [x,y]')
            for v in n:
                number(v, -3000, 3000)
        need(len({tuple(n) for n in nodes}) == len(nodes), '不要重复锚点')
        if p['closed']:
            pts = [tuple(n) for n in nodes]
            bad = geometry.conflicts({'CUT': geometry.edges(pts + [pts[0]])})
            need(not bad, '路径自交或退化 ' + str(sorted(bad)))


def validate(tool, args):
    need(tool in ('studio_cdr_compose', 'studio_cdr_inspect'), '未知 CDR 操作')
    if tool == 'studio_cdr_inspect':
        keys(args, ['output'])
        component(args['output'])
        return
    keys(args, COMPOSE['required'], ['bleed_mm', 'version'])
    component(args['output'])
    for key in ('width_mm', 'height_mm'):
        number(args[key], 5, 1500)
    number(args.get('bleed_mm', 0), 0, 50)
    need(args.get('version', 0) in (0, 15, 20, 21, 24), '不支持的 CDR 兼容版本')
    names = set()
    seen = set()
    printable = False
    for layer in sequence(args['layers'], 1, 30):
        keys(layer, ['name', 'items'])
        lname = component(layer['name']).upper()
        need(lname not in names, '图层不可重名')
        names.add(lname)
        is_cut = cut(lname)
        printable |= not (is_cut or lname.startswith(('GUIDE', 'NOTE')))
        for obj in sequence(layer['items'], 1, 500):
            need(type(obj) is dict, '对象无效')
            key = component(obj.get('name')).casefold()
            need(key not in seen, '对象名称必须唯一')
            seen.add(key)
            need('fill' in obj or 'stroke' in obj, '必须设置 CMYK 填色或描边')
            for field in ('fill', 'stroke'):
                if field in obj:
                    for v in sequence(obj[field], 4, 4):
                        number(v, 0, 100)
            need(('mm' in obj) == ('stroke' in obj), '描边与线宽必须一起给出')
            if 'stroke' in obj:
                width = number(obj['mm'], 0.01, 60)
                if lname.startswith(('FOIL', '烫金')):
                    need(width > 0.2, '烫金线须大于 0.2 mm')
                if lname.startswith(('SCREEN', '丝印', 'WHITE', '白墨')):
                    need(width >= 0.3, '丝印或白墨线须达到 0.3 mm')
            p = {k: v for k, v in obj.items() if k not in ('name', 'stroke', 'mm', 'fill')}
            if is_cut:
                need('stroke' in obj and 'fill' not in obj, '刀线须为无填充描边')
            shape(p, is_cut or 'fill' in obj, is_cut)
    need(printable, '须至少提供一个可印刷图层')


def _app(connected=None):
    """Early-bound CorelDRAW application object (reuses the connected instance, compatible across CDR 20-27+)."""
    pythoncom.CoInitialize()
    progid = _resolve_progid()
    try:
        return gencache.EnsureDispatch(progid)
    except Exception:
        if connected is not None:
            return connected
        return Dispatch(progid)


def _find_layer(page, name):
    for i in range(1, page.Layers.Count + 1):
        if page.Layers.Item(i).Name == name:
            return page.Layers.Item(i)
    return None


def _mark_layer(page, name):
    # CorelDRAW raises once for a successful CreateLayer, so never trust the exception.
    if _find_layer(page, name) is not None:
        return _find_layer(page, name)
    try:
        page.CreateLayer(name)
    except Exception:
        pass
    layer = _find_layer(page, name)
    need(layer is not None, '无法创建图层 ' + name)
    return layer


def _cmyk(app, ink):
    return app.CreateCMYKColor(float(ink[0]), float(ink[1]), float(ink[2]), float(ink[3]))


def _paint(app, shape_, obj):
    if 'fill' in obj:
        shape_.Fill.UniformColor.CMYKAssign(*[float(v) for v in obj['fill']])
    if 'stroke' in obj:
        shape_.Outline.Color = _cmyk(app, obj['stroke'])
        shape_.Outline.Width = float(obj['mm'])
    else:
        shape_.Outline.Width = 0


def _draw(app, doc, layer, page, obj, height):
    """Create one shape. Work order is y-down page-relative; CorelDRAW is y-up document-absolute."""
    lx, ty = float(page.LeftX), float(page.TopY)
    if obj['kind'] in ('rect', 'ellipse'):
        x, y, w, h = [float(v) for v in obj['box']]
        left, right = lx + x, lx + x + w
        top, bottom = ty - y, ty - (y + h)
        if obj['kind'] == 'rect':
            shape_ = layer.CreateRectangle(left, bottom, right, top)
        else:
            shape_ = layer.CreateEllipse(left, bottom, right, top)
    else:
        nodes = [tuple(float(v) for v in n) for n in obj['nodes']]
        curve = doc.CreateCurve()
        sub = curve.CreateSubPath(lx + nodes[0][0], ty - nodes[0][1])
        for x, y in nodes[1:]:
            sub.AppendLineSegment(lx + x, ty - y, False)
        if obj['closed']:
            sub.Closed = True
        shape_ = layer.CreateCurve(curve)
    _paint(app, shape_, obj)
    try:
        shape_.Name = obj['name']
    except Exception:
        pass
    return shape_


def _read_shape(app, page, s):
    """Page-relative geometry + paint, in mm with a top-left origin and y down."""
    lx, ty = float(page.LeftX), float(page.TopY)
    data = dict(name=str(s.Name), kind=int(s.Type),
                rel_x=round(float(s.PositionX) - lx, 4),
                rel_top=round(ty - float(s.PositionY), 4),
                width=round(float(s.SizeWidth), 4), height=round(float(s.SizeHeight), 4),
                stroke_width=round(float(s.Outline.Width), 4), stroke=None, fill=None, nodes=[])
    try:
        col = s.Outline.Color
        if int(col.Type) == 2:
            data['stroke'] = [round(float(col.CMYKCyan), 2), round(float(col.CMYKMagenta), 2),
                              round(float(col.CMYKYellow), 2), round(float(col.CMYKBlack), 2)]
    except Exception:
        pass
    try:
        if int(s.Fill.Type) != 0:
            col = s.Fill.UniformColor
            if int(col.Type) == 2:
                data['fill'] = [round(float(col.CMYKCyan), 2), round(float(col.CMYKMagenta), 2),
                                round(float(col.CMYKYellow), 2), round(float(col.CMYKBlack), 2)]
    except Exception:
        pass
    try:
        subs = s.Curve.SubPaths
        for k in range(1, subs.Count + 1):
            sp = subs.Item(k)
            for n in range(1, sp.Nodes.Count + 1):
                nd = sp.Nodes.Item(n)
                data['nodes'].append([round(float(nd.PositionX) - lx, 4), round(ty - float(nd.PositionY), 4)])
    except Exception:
        pass
    return data


def _read_document(app, path):
    doc = None
    try:
        doc = app.OpenDocument(str(path))
        doc.Unit = UNIT_MM
        page = doc.ActivePage
        data = dict(width_mm=round(float(page.SizeWidth), 4), height_mm=round(float(page.SizeHeight), 4),
                    layers=[], shapes=[])
        for i in range(1, page.Layers.Count + 1):
            layer = page.Layers.Item(i)
            data['layers'].append(dict(name=str(layer.Name), shapes=int(layer.Shapes.Count)))
        for i in range(1, page.Shapes.Count + 1):
            s = page.Shapes.Item(i)
            row = _read_shape(app, page, s)
            try:
                row['layer'] = str(s.Layer.Name)
            except Exception:
                row['layer'] = ''
            data['shapes'].append(row)
        return data
    finally:
        if doc is not None:
            try:
                doc.Close()
            except Exception:
                pass


def _digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=True, sort_keys=True).encode()).hexdigest()


def _same_ring(expected, actual, tol=0.05):
    """Closed paths may start at any node; compare as cyclic sequences."""
    if len(expected) != len(actual):
        return False
    n = len(expected)
    for shift in range(n):
        if all(abs(expected[i][0] - actual[(i + shift) % n][0]) < tol and
               abs(expected[i][1] - actual[(i + shift) % n][1]) < tol for i in range(n)):
            return True
    return False


def _verify(job, drawing, tol=0.05):
    """Compare the reopened document against the work order, page-relative.

    tol: positional tolerance in mm. The X5 legacy stream (riffData) quantises
    coordinates and can shift readings by ~0.06 mm, so compatible copies are
    verified with a wider tolerance while the master keeps the strict one.
    """
    need(abs(drawing['width_mm'] - job['width_mm']) < 0.02 and
         abs(drawing['height_mm'] - job['height_mm']) < 0.02, '复开页面尺寸偏差')
    by_name = {}
    for s in drawing['shapes']:
        by_name.setdefault((s['layer'], s['name']), []).append(s)
    for layer in job['layers']:
        lname = layer['name']
        read = next((l for l in drawing['layers'] if l['name'] == lname), None)
        need(read is not None, '复开缺少图层 ' + lname)
        need(read['shapes'] == len(layer['items']), '图层形状数不符 ' + lname)
        for obj in layer['items']:
            group = by_name.pop((lname, obj['name']), [])
            need(group, '复开缺少对象 ' + obj['name'])
            s = group[0]
            if obj['kind'] in ('rect', 'ellipse'):
                x, y, w, h = obj['box']
                need(abs(s['rel_x'] - x) < tol and abs(s['rel_top'] - y) < tol, '位置不符 ' + obj['name'])
                need(abs(s['width'] - w) < tol and abs(s['height'] - h) < tol, '尺寸不符 ' + obj['name'])
            else:
                nodes = obj['nodes']
                actual = s['nodes']
                if obj['closed']:
                    need(_same_ring(nodes, actual, tol), '节点序列不符（闭合环） ' + obj['name'])
                else:
                    need(len(actual) == len(nodes), '节点数不符 ' + obj['name'])
                    for i, (n, an) in enumerate(zip(nodes, actual)):
                        need(abs(an[0] - n[0]) < tol and abs(an[1] - n[1]) < tol,
                             '节点 %d 不符 %s' % (i, obj['name']))
            if 'stroke' in obj:
                need(s['stroke'] is not None and max(abs(a - b) for a, b in zip(s['stroke'], obj['stroke'])) < 0.6,
                     '描边 CMYK 不符 ' + obj['name'])
                need(abs(s['stroke_width'] - obj['mm']) < 0.02, '线宽不符 ' + obj['name'])
            else:
                need((s['stroke'] is None) and abs(s['stroke_width']) < 0.02, '存在额外描边 ' + obj['name'])
            if 'fill' in obj:
                need(s['fill'] is not None and max(abs(a - b) for a, b in zip(s['fill'], obj['fill'])) < 0.6,
                     '填色 CMYK 不符 ' + obj['name'])
            else:
                need(s['fill'] is None, '存在额外填色 ' + obj['name'])
    need(not by_name, '存在未声明对象')


def _compose(app, job, dest, tmp):
    doc = None
    try:
        doc = app.CreateDocument()
        doc.Unit = UNIT_MM
        page = doc.ActivePage
        page.SetSize(float(job['width_mm']), float(job['height_mm']))
        need(abs(float(page.SizeWidth) - job['width_mm']) < 0.01 and
             abs(float(page.SizeHeight) - job['height_mm']) < 0.01, '页面尺寸设置失败')
        for layer_job in job['layers']:
            layer = _mark_layer(page, layer_job['name'])
            layer.Activate()
            for obj in layer_job['items']:
                _draw(app, doc, layer, page, obj, job['height_mm'])
        master = tmp / 'master.cdr'
        opts = app.CreateStructSaveAsOptions()
        doc.SaveAs(str(master), opts)
        need(master.is_file() and master.stat().st_size > 0, 'CDR 保存失败')
        compatible = None
        version = int(job.get('version', 0))
        if version:
            compatible = tmp / ('master_cdr%d.cdr' % version)
            # CorelDRAW v23+ saves CDR in a ZIP container; opts.Version 16..26 only
            # changes the internal declaration, and older CorelDRAW cannot open ZIP.
            # Only Version=15 embeds the legacy RIFF stream (content/riffData.cdr),
            # so extract it as the truly backwards-compatible file (X5 format,
            # openable by X5 through the current release).
            opts.Version = 15
            doc.SaveAs(str(compatible), opts)
            need(compatible.is_file() and compatible.stat().st_size > 0, 'CDR 兼容版本保存失败')
            with zipfile.ZipFile(str(compatible)) as zf:
                riff = zf.read('content/riffData.cdr')
            need(riff[:4] == b'RIFF', '兼容版本未产生传统格式数据')
            compatible.write_bytes(riff)
            need(compatible.is_file() and compatible.stat().st_size > 0, 'CDR 兼容版本提取失败')
        return dict(master=master, compatible=compatible)
    finally:
        if doc is not None:
            try:
                doc.Close()
            except Exception:
                pass


def operate(app, name, args):
    validate(name, args)
    root = workspace()
    dest = inside(root, args['output'])
    create = name == 'studio_cdr_compose'
    version = 0
    if create:
        need(not dest.exists(), '任务目录已存在，请使用新名称')
        job = {'bleed_mm': 0, 'version': 0, **args}
        version = int(job.get('version', 0))
    else:
        manifest = inside(dest, 'verification.json')
        need(manifest.stat().st_size < 5000000, '工作单过大')
        record = json.loads(manifest.read_text('utf8'))
        job = record['job']
        validate('studio_cdr_compose', job)
        need(job['output'] == args['output'], '任务目录名不符')
        version = int(job.get('version', 0))
        names = ['master.cdr'] + (['master_cdr%d.cdr' % version] if version else [])
        for f in names:
            need(sha(inside(dest, f)) == record['files'][f], '文件已更改 ' + f)
    cdr = _app(app)
    with tempfile.TemporaryDirectory(prefix='WS_CDR_', ignore_cleanup_errors=True) as td:
        tmp = Path(td).resolve()
        if create:
            made = _compose(cdr, job, dest, tmp)
            drawing = _read_document(cdr, made['master'])
            _verify(job, drawing)
            if made['compatible'] is not None:
                drawing_compat = _read_document(cdr, made['compatible'])
                _verify(job, drawing_compat, tol=0.15)
            digest = _digest(drawing)
            files = {'master.cdr': sha(made['master'])}
            if made['compatible'] is not None:
                files[made['compatible'].name] = sha(made['compatible'])
            readback = dict(version=str(cdr.Version), geometry_sha256=digest,
                            width_mm=drawing['width_mm'], height_mm=drawing['height_mm'],
                            layers=[l['name'] for l in drawing['layers']], shapes=len(drawing['shapes']),
                            compatible=(int(job.get('version', 0)) or None),
                            detail=drawing['shapes'])
            dest.mkdir(exist_ok=False)
            sources = [(made['master'], 'master.cdr')]
            if made['compatible'] is not None:
                sources.append((made['compatible'], made['compatible'].name))
            for src, key in sources:
                with src.open('rb') as f, (dest / src.name).open('xb') as target:
                    target.write(f.read())
                need(sha(dest / src.name) == files[key], '导出文件写入错误')
            with (dest / 'verification.json').open('x', encoding='utf8') as file:
                json.dump({'job': job, 'files': files, 'readback': readback}, file, ensure_ascii=False, indent=2)
            return dict(output=str(dest), reopened=True, deliverable=True, **readback)
        else:
            import shutil
            shutil.copyfile(inside(dest, 'master.cdr'), tmp / 'master.cdr')
            need(sha(tmp / 'master.cdr') == record['files']['master.cdr'], 'CDR 副本不一致')
            drawing = _read_document(cdr, tmp / 'master.cdr')
            digest = _digest(drawing)
            need(digest == record['readback']['geometry_sha256'], 'CDR 复开几何不一致')
            need(abs(drawing['width_mm'] - job['width_mm']) < 0.01 and
                 abs(drawing['height_mm'] - job['height_mm']) < 0.01, 'CDR 复开页面尺寸不符')
            return dict(output=str(dest), reopened=True, deliverable=True,
                        version=str(cdr.Version), geometry_sha256=digest,
                        layers=[l['name'] for l in drawing['layers']], shapes=len(drawing['shapes']),
                        width_mm=drawing['width_mm'], height_mm=drawing['height_mm'])

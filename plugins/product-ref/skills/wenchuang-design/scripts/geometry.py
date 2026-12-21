"""Millimetre preflight. Curves are sampled for inspection, never for machining."""
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

NUM = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
IDENTITY = (1, 0, 0, 1, 0, 0)
EPS = 1e-6
SHAPES = ('rect', 'path', 'polygon', 'polyline', 'circle', 'ellipse', 'line')
CUT_PREFIXES = ('CUT', '刀线', '刀版')
OPEN_PROCESS_PREFIXES = ('FOLD', '折痕', '折线', '压痕', 'CREASE', 'SCREEN_TICKS', '刻度')
PROCESS_PREFIXES = CUT_PREFIXES + ('FOIL', 'SCREEN', '烫金', '丝印') + OPEN_PROCESS_PREFIXES
HEX64_RE = re.compile(r'^[0-9a-f]{64}$')
PENDING_RE = re.compile(r'待核|未确认|待定|待补|待查')


def require(ok, why):
    if not ok:
        raise ValueError(why)


def number(v):
    n = float(v)
    require(math.isfinite(n) and abs(n) < 1e8, '坐标超界')
    return n


def tokens(t, letters=False):
    rx = NUM + (r'|[a-zA-Z]' if letters else '')
    require(not re.sub(rx, '', t).strip(' \n\r\t,'), '不支持的坐标或单位')
    return re.findall(rx, t)


def compose(m, n):
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * l + e, b * k + d * l + f


def transform(m, text):
    while text.strip(' ,\r\n\t'):
        t = re.match(r'[\s,]*(\w+)\s*\(([^()]*)\)', text)
        require(t, '未识别 SVG 变换')
        name, p = t[1], list(map(number, tokens(t[2])))
        text = text[t.end():]
        if name == 'matrix' and len(p) == 6:
            n = tuple(p)
        elif name == 'translate' and len(p) in (1, 2):
            n = (1, 0, 0, 1, p[0], (p + [0])[1])
        elif name == 'scale' and len(p) in (1, 2):
            n = (p[0], 0, 0, p[-1], 0, 0)
        elif name == 'rotate' and len(p) in (1, 3):
            a = math.radians(p[0])
            c, s = math.cos(a), math.sin(a)
            x, y = (p + [0, 0])[1:3]
            n = (c, s, -s, c, x - x * c + y * s, y - x * s - y * c)
        elif name == 'skewX' and len(p) == 1:
            require(abs(math.cos(math.radians(p[0]))) > 1e-9, '变换角度无效')
            n = (1, 0, math.tan(math.radians(p[0])), 1, 0, 0)
        elif name == 'skewY' and len(p) == 1:
            require(abs(math.cos(math.radians(p[0]))) > 1e-9, '变换角度无效')
            n = (1, math.tan(math.radians(p[0])), 0, 1, 0, 0)
        else:
            raise ValueError('请先展开变换 ' + name)
        m = compose(m, n)
    require(abs(m[0] * m[3] - m[1] * m[2]) > 1e-12, '变换压扁轮廓')
    return m


def _sample_svg_arc(p0, rx, ry, x_rot_deg, large_arc, sweep, p1, steps=64):
    """Sample an SVG 2 elliptical arc (W3C SVG 2 Appendix F.6.5-F.6.6) from p0 to p1."""
    if abs(p1 - p0) < 1e-12:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-12 or ry < 1e-12:
        return [p1]
    phi = math.radians(x_rot_deg % 360.0)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx2 = (p0.real - p1.real) / 2.0
    dy2 = (p0.imag - p1.imag) / 2.0
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2

    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s

    rx2, ry2 = rx * rx, ry * ry
    x1p2, y1p2 = x1p * x1p, y1p * y1p
    num = max(0.0, rx2 * ry2 - rx2 * y1p2 - ry2 * x1p2)
    den = rx2 * y1p2 + ry2 * x1p2
    coef = math.sqrt(num / den) if den > 1e-18 else 0.0
    if large_arc == sweep:
        coef = -coef
    cxp = coef * (rx * y1p / ry)
    cyp = coef * (-ry * x1p / rx)
    cx = cos_p * cxp - sin_p * cyp + (p0.real + p1.real) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (p0.imag + p1.imag) / 2.0

    def vec_angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        mag = math.hypot(ux, uy) * math.hypot(vx, vy)
        if mag < 1e-18:
            return 0.0
        cos_a = max(-1.0, min(1.0, dot / mag))
        ang = math.acos(cos_a)
        return -ang if (ux * vy - uy * vx) < 0 else ang

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = vec_angle(1.0, 0.0, ux, uy)
    dtheta = vec_angle(ux, uy, vx, vy)
    if not sweep and dtheta > 0:
        dtheta -= 2.0 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2.0 * math.pi

    n_seg = max(16, int(math.ceil(steps * abs(dtheta) / (math.pi / 2.0))))
    out = []
    for j in range(1, n_seg + 1):
        ang = theta1 + dtheta * (j / n_seg)
        ex = rx * math.cos(ang)
        ey = ry * math.sin(ang)
        x = cos_p * ex - sin_p * ey + cx
        y = sin_p * ex + cos_p * ey + cy
        out.append(complex(x, y))
    out[-1] = p1
    return out


def _read_path_tokens(d):
    """Tokenize SVG 2 path data including compact arc flags like `A10 10 0 0120 30`."""
    i, n = 0, len(d)
    num_re = re.compile(NUM)

    def skip_ws():
        nonlocal i
        while i < n and d[i] in ' \t\r\n,':
            i += 1

    def read_num():
        skip_ws()
        m = num_re.match(d, i)
        require(m, 'SVG 路径缺少数值参数')
        i_end = m.end()
        val = number(m.group(0))
        return val, i_end

    def read_flag():
        skip_ws()
        require(i < n and d[i] in '01', 'SVG 弧命令标志位须为 0 或 1')
        return int(d[i]), i + 1

    cmd = ''
    while True:
        skip_ws()
        if i >= n:
            break
        if d[i].isalpha():
            cmd = d[i]
            i += 1
        else:
            require(cmd, 'SVG 路径缺少命令字母')
        k = cmd.upper()
        if k == 'Z':
            yield ('Z', [])
            cmd = ''
            continue
        if k == 'A':
            rx, i = read_num()
            ry, i = read_num()
            rot, i = read_num()
            large, i = read_flag()
            sweep, i = read_flag()
            x, i = read_num()
            y, i = read_num()
            yield (cmd, [rx, ry, rot, large, sweep, x, y])
            continue
        size = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2).get(k)
        require(size, '不支持的 SVG 路径命令 ' + cmd)
        vals = []
        for _ in range(size):
            v, i = read_num()
            vals.append(v)
        yield (cmd, vals)
        if k == 'M':
            cmd = 'l' if cmd.islower() else 'L'


def path_data(d):
    pt, prev, cp, line = 0j, '', 0j, []
    for cmd, vals in _read_path_tokens(d):
        k = cmd.upper()
        if k == 'Z':
            require(line, '空闭合路径')
            pt = line[0]
            yield line + [pt], True
            prev, line = 'Z', []
            continue
        offset = pt if cmd.islower() else 0j
        if k == 'M':
            if line:
                yield line, False
            pt = complex(vals[0], vals[1]) + offset
            line = [pt]
            prev = 'M'
            continue
        require(line, '子路径须从 M 开始')
        if k == 'H':
            line.append(complex(vals[0] + offset.real, pt.imag))
        elif k == 'V':
            line.append(complex(pt.real, vals[0] + offset.imag))
        elif k == 'L':
            line.append(complex(vals[0], vals[1]) + offset)
        elif k == 'A':
            rx, ry, rot, large, sweep, x, y = vals
            target = complex(x, y) + offset
            line.extend(_sample_svg_arc(pt, rx, ry, rot, large, sweep, target))
        else:
            pts = [complex(x, y) + offset for x, y in zip(vals[::2], vals[1::2])]
            if k in 'ST':
                pts.insert(0, 2 * pt - cp if prev and prev in ('CS' if k == 'S' else 'QT') else pt)
            cp = pts[-2]
            for j in range(1, 129):
                t = j / 128
                u = 1 - t
                if len(pts) == 3:
                    line.append(pt * u**3 + 3 * pts[0] * u * u * t + 3 * pts[1] * u * t * t + pts[2] * t**3)
                else:
                    line.append(pt * u * u + 2 * pts[0] * u * t + pts[1] * t * t)
        pt, prev = line[-1], k
    if line:
        yield line, False


def shapes(e, tag):
    def val(k, default=0):
        return number(e.get(k, default))
    if tag == 'path':
        yield from path_data(e.get('d', ''))
        return
    if tag == 'line':
        yield [complex(val('x1'), val('y1')), complex(val('x2'), val('y2'))], False
        return
    if tag in ('polygon', 'polyline'):
        vs = list(map(number, tokens(e.get('points', ''))))
        require(len(vs) >= 4 and len(vs) % 2 == 0, '多边形坐标无效')
        pts = list(map(complex, vs[::2], vs[1::2]))
        yield pts + [pts[0]] if tag == 'polygon' else pts, tag == 'polygon'
        return
    if tag == 'rect':
        x, y, w, h = (val(k) for k in ('x', 'y', 'width', 'height'))
        require(min(w, h) > 0, '矩形宽高无效')
        a, b = min(val('rx', val('ry')), w / 2), min(val('ry', val('rx')), h / 2)
        require(min(a, b) >= 0, '圆角无效')
        if min(a, b) == 0:
            p = complex(x, y)
            yield [p, p + w, p + w + 1j * h, p + 1j * h, p], True
            return
        centers = [(x + w - a, y + h - b), (x + a, y + h - b), (x + a, y + b), (x + w - a, y + b)]
    else:
        a, b = (val('r'),) * 2 if tag == 'circle' else (val('rx'), val('ry'))
        require(min(a, b) > 0, '圆半径无效')
        centers = [(val('cx'), val('cy'))] * 4
    pts = []
    for j, (x, y) in enumerate(centers):
        for k in range(65):
            t = (64 * j + k) * math.pi / 128
            pts.append(complex(x + a * math.cos(t), y + b * math.sin(t)))
    yield pts + [pts[0]], True


def point(z):
    return round(z.real, 5), round(z.imag, 5)


def edges(pts):
    return [tuple(sorted((a, b))) for a, b in zip(pts, pts[1:]) if a != b]


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _seg_len(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _polyline_len(pts):
    return sum(_seg_len(a, b) for a, b in zip(pts, pts[1:]))


def _conflicts_detailed(groups):
    issues = set()
    records = []
    for layer, lines in groups.items():
        active = []
        seen = set()
        require(len(lines) < 120000, '几何过多，请分版检查')
        for a, b in sorted(lines):
            if (a, b) in seen:
                msg = f'{layer} 同层存在重复刀线或重复描边 {a}'
                issues.add(msg)
                records.append({'图层': layer, '类型': '重复线段', '位置mm': [a, b], '说明': msg,
                                '可自动去重': layer.startswith(CUT_PREFIXES)})
                break
            seen.add((a, b))
            active = [(c, d) for c, d in active if d[0] >= a[0]]
            for c, d in active:
                if max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1]):
                    continue
                u, v, w, x = cross(a, b, c), cross(a, b, d), cross(c, d, a), cross(c, d, b)
                if max(map(abs, (u, v, w, x))) < 1e-9:
                    if max(a, c) < min(b, d):
                        msg = f'{layer} 共线重叠 {a}–{b} 与 {c}–{d}'
                        issues.add(msg)
                        records.append({'图层': layer, '类型': '共线重叠', '位置mm': [a, b, c, d], '说明': msg, '可自动去重': False})
                elif u * v <= 0 and w * x <= 0 and not ({a, b} & {c, d}):
                    if layer.startswith(CUT_PREFIXES) or (u * v < 0 and w * x < 0):
                        msg = f'{layer} 交叉或自交 {a}–{b} 与 {c}–{d}'
                        issues.add(msg)
                        records.append({'图层': layer, '类型': '交叉或自交', '位置mm': [a, b, c, d], '说明': msg, '可自动去重': False})
                if len(issues) >= 8:
                    return issues, records
            active.append((a, b))
        if layer.startswith(CUT_PREFIXES):
            deg = Counter(p for seg in lines for p in seg)
            bad_pts = [p for p, cnt in deg.items() if cnt != 2]
            if bad_pts:
                msg = layer + ' 存在未闭合刀线、重合端点或分叉'
                issues.add(msg)
                records.append({'图层': layer, '类型': '未闭合或分叉', '位置mm': bad_pts[:4], '说明': msg, '可自动去重': False})
    return issues, records


def conflicts(groups):
    return _conflicts_detailed(groups)[0]


def _parse_svg_internal(root, candidates=None, fragment_mm=0.25):
    require(root.tag.split('}')[-1] == 'svg', '不是 SVG 文档')
    groups, aligned, ticks, notes = defaultdict(list), {}, [], set()
    art_strokes, art_fills = [], []
    issue_records = []
    embedded_images = []
    vb = list(map(number, tokens(root.get('viewBox', ''))))
    require(len(vb) == 4 and min(vb[2:]) > 0 and all(root.get(k, '').endswith('mm') for k in ('width', 'height')),
            '工程 SVG 需 mm 宽高和 viewBox')
    W, H = [number(root.get(k)[:-2]) for k in ('width', 'height')]
    scale = W / vb[2]
    require(scale > 0 and abs(scale - H / vb[3]) < 1e-6, 'SVG 比例不一致')
    shape_idx = [0]

    def walk(e, m, layer='', group='', style=None):
        tag = e.tag.split('}')[-1]
        label = e.get('{http://www.inkscape.org/namespaces/inkscape}label') or e.get('id', '')
        key = label.upper()
        if key.startswith(PROCESS_PREFIXES):
            layer = key
        if tag in ('defs', 'metadata', 'desc', 'title'):
            return
        if tag == 'image':
            embedded_images.append(label or f'image#{len(embedded_images) + 1}')
            return
        require(tag in SHAPES + ('svg', 'g', 'text', 'tspan', 'title'), '须先展开或移除 ' + tag)
        require(tag != 'svg' or e is root, '请先展开嵌套 SVG')
        m = transform(m, e.get('transform', ''))
        css = {k.strip(): v.strip() for k, v in (s.split(':', 1) for s in e.get('style', '').split(';') if ':' in s)}
        info = {**(style or {}), **e.attrib, **css}
        require(not any(k in info for k in ('clip-path', 'mask', 'vector-effect', 'stroke-dasharray')) and 'transform' not in css,
                '须先展开裁切、虚线或样式变换')
        if tag == 'g' and label:
            group = label
        if tag in SHAPES:
            shape_idx[0] += 1
            obj_id = e.get('id') or f'{tag}#{shape_idx[0]}'
            cut = layer.startswith(CUT_PREFIXES)
            is_open_proc = layer.startswith(OPEN_PROCESS_PREFIXES)
            if not group and info.get('stroke', 'none') != 'none':
                notes.add('有未分组描边，请明确工艺层')
            a, b, c, d, x, y = m
            if info.get('display') == 'none' or info.get('visibility') == 'hidden':
                notes.add('含隐藏路径，请先清理')
                issue_records.append({'图层': layer or group or 'ROOT', '对象': obj_id, '类型': '隐藏路径', '位置mm': [], '说明': '含隐藏路径，请先清理', '可自动去重': False})
            if layer.startswith(('FOIL', '烫金', '丝印', 'SCREEN')) and not is_open_proc and info.get('stroke', 'none') != 'none':
                raw = info.get('stroke-width', '1')
                s = (abs(complex(a + d, b - c)) - abs(complex(a - d, b + c))) / 2
                width = abs(s) * number(raw.removesuffix('mm').removesuffix('px')) * (min(1 / scale, 96 / 25.4) if raw.endswith('mm') else 1)
                if layer.startswith(('FOIL', '烫金')) and width <= 0.2000001:
                    notes.add('烫金描边须大于 0.2 mm')
                    issue_records.append({'图层': layer, '对象': obj_id, '类型': '线宽不足', '位置mm': [], '说明': '烫金描边须大于 0.2 mm', '可自动去重': False})
                if layer.startswith(('SCREEN', '丝印')) and width < 0.2999999:
                    notes.add('丝印描边小于 0.3 mm')
                    issue_records.append({'图层': layer, '对象': obj_id, '类型': '线宽不足', '位置mm': [], '说明': '丝印描边小于 0.3 mm', '可自动去重': False})
            chunks = list(shapes(e, tag))
            require(chunks, '空路径')
            for line, closed in chunks:
                pts = [point(complex(a * p.real + c * p.imag + x, b * p.real + d * p.imag + y)) for p in line]
                segs = edges(pts)
                require(segs, '孤立节点或零长度路径')
                total_len = _polyline_len(pts)
                if cut:
                    if not closed or len(segs) < 3:
                        msg = '存在疑似未闭合刀线'
                        notes.add(msg)
                        issue_records.append({'图层': layer, '对象': obj_id, '类型': '未闭合刀线', '位置mm': [pts[0], pts[-1]], '说明': msg, '可自动去重': False})
                    if total_len < fragment_mm:
                        msg = f'{layer} 存在疑似碎段（总长 {total_len:.3f} mm）'
                        notes.add(msg)
                        issue_records.append({'图层': layer, '对象': obj_id, '类型': '碎段', '位置mm': [pts[0]], '说明': msg, '可自动去重': False})
                    if any(not (-EPS <= u <= W + EPS and -EPS <= v <= H + EPS) for u, v in pts):
                        msg = '刀线越出版面'
                        notes.add(msg)
                        issue_records.append({'图层': layer, '对象': obj_id, '类型': '越界', '位置mm': [pts[0]], '说明': msg, '可自动去重': False})
                if candidates is not None and cut and closed and len(chunks) == 1 and not len(e):
                    candidates[e] = (layer, _canonical_contour_key(segs))
                if layer:
                    groups[layer].extend(segs)
                else:
                    if info.get('stroke', 'none') != 'none':
                        art_strokes.extend(segs)
                    if info.get('fill', 'none') != 'none':
                        art_fills.extend(segs)
                if 'TICK' in layer or '刻度' in layer:
                    ticks.extend(u[0] for u, v in segs if abs(u[0] - v[0]) <= 1e-4)
                link = e.get('data-align')
                if link:
                    norm_segs = _canonical_contour_key(segs)
                    if aligned.setdefault(link, norm_segs) != norm_segs:
                        msg = '跨层同标记轮廓不一致 ' + link
                        notes.add(msg)
                        issue_records.append({'图层': layer or group or 'ROOT', '对象': obj_id, '类型': '跨层配准不一致', '位置mm': [pts[0]], '说明': msg, '可自动去重': False})
        for child in e:
            walk(child, m, layer, group, info)

    walk(root, (scale, 0, 0, scale, -vb[0] * scale, -vb[1] * scale))
    require(groups or art_strokes or art_fills or embedded_images, '空 SVG')
    cuts = [seg for k, ss in groups.items() if k.startswith(CUT_PREFIXES) for seg in ss]
    c_notes, c_recs = _conflicts_detailed({k: v for k, v in groups.items() if k != 'ART'})
    notes |= c_notes
    issue_records.extend(c_recs)
    # Artwork intersections are normal: fill+stroke outlines and adjacent fills share edges
    # deliberately. Only two coincident strokes (drawn twice) are a definitive duplicate.
    if len(art_strokes) != len(set(art_strokes)):
        msg = '普通图稿含重叠边，请核对叠印及挖空'
        notes.add(msg)
        issue_records.append({'图层': 'ART', '对象': 'ART', '类型': '重复描边', '位置mm': [], '说明': msg, '可自动去重': False})
    return W, H, cuts, sorted(ticks), notes, issue_records, embedded_images, groups, art_strokes, art_fills


def svg_data(root, candidates=None):
    W, H, cuts, ticks, notes, _, embedded_images, groups, art_strokes, art_fills = _parse_svg_internal(root, candidates)
    require(groups or art_strokes or art_fills, '空 SVG（仅含位图或无可解析矢量路径）')
    return W, H, cuts, ticks, notes


def inspect_geometry(root, tol_mm=0.05):
    """17-2 structured conflict report with layer, object, mm location, and auto-dedup eligibility."""
    W, H, cuts, ticks, notes, records, embedded, groups, art_strokes, art_fills = _parse_svg_internal(root)
    return {
        '画布mm': [W, H],
        '刀线段数': len(cuts),
        '刻度数': len(ticks),
        '嵌入位图': embedded,
        '图稿矢量数': len(art_strokes) + len(art_fills),
        '工艺层': sorted(groups),
        '冲突项': sorted(notes),
        '定位明细': records,
        '容差mm': tol_mm,
        '状态': '不通过' if notes else '通过',
    }


def _sample_dxf_bulge(p0, p1, bulge, steps=64):
    """Sample a DXF LWPOLYLINE bulge arc (bulge = tan(included_angle / 4)) from p0 to p1."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    chord = math.hypot(dx, dy)
    if chord < 1e-12 or abs(bulge) < 1e-12:
        return [p1]
    theta = 4.0 * math.atan(bulge)
    sin_half = math.sin(abs(theta) / 2.0)
    if sin_half < 1e-12:
        return [p1]
    r = chord / (2.0 * sin_half)
    # Signed distance from chord midpoint to center along left normal
    h_dist = (chord / 2.0) * (1.0 - bulge * bulge) / (2.0 * bulge)
    mx, my = (p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0
    nx, ny = -dy / chord, dx / chord
    cx, cy = mx + nx * h_dist, my + ny * h_dist
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    n_seg = max(16, int(math.ceil(steps * abs(theta) / (math.pi / 2.0))))
    out = []
    for j in range(1, n_seg + 1):
        ang = a0 + theta * (j / n_seg)
        out.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    out[-1] = p1
    return out


def dxf_data(path):
    rows = path.read_text('utf-8-sig').strip().splitlines()
    require(len(rows) % 2 == 0 and rows[-1].strip() == 'EOF', 'DXF 不完整')
    pairs = [(int(k), v.strip()) for k, v in zip(rows[::2], rows[1::2])]
    require((9, '$INSUNITS') in pairs and pairs[pairs.index((9, '$INSUNITS')) + 1] == (70, '4'), 'DXF 必须明确使用毫米')
    i = pairs.index((2, 'ENTITIES')) + 1
    groups = defaultdict(list)
    while pairs[i] != (0, 'ENDSEC'):
        code, kind = pairs[i]
        require(code == 0, 'DXF 实体损坏')
        i += 1
        start = i
        while pairs[i][0] != 0:
            i += 1
        item = pairs[start:i]
        data = dict(item)
        layer = data.get(8, '0').upper()
        if not layer.startswith(CUT_PREFIXES):
            continue
        require(not any(k in (30, 31, 38, 210, 220) and number(v) != 0 or k == 230 and number(v) != 1 for k, v in item),
                'DXF 非平面，须展开到 XY 平面')
        if kind == 'LINE':
            pts = [(number(data[j]), number(data[j + 10])) for j in (10, 11)]
        elif kind == 'CIRCLE':
            elem = ET.Element('circle', cx=data[10], cy=data[20], r=data[40])
            pts = list(map(point, next(shapes(elem, 'circle'))[0]))
        elif kind == 'ARC':
            cx, cy, r = number(data[10]), number(data[20]), number(data[40])
            require(r > 0, 'DXF 圆弧半径无效')
            a0 = math.radians(number(data[50]))
            a1 = math.radians(number(data[51]))
            sweep = (a1 - a0) % (2.0 * math.pi)
            if sweep <= 1e-12:
                sweep = 2.0 * math.pi
            n_seg = max(16, int(math.ceil(64 * sweep / (math.pi / 2.0))))
            pts = [(cx + r * math.cos(a0 + sweep * j / n_seg), cy + r * math.sin(a0 + sweep * j / n_seg))
                   for j in range(n_seg + 1)]
        elif kind == 'LWPOLYLINE':
            verts = []
            cur_x = None
            cur_y = None
            cur_b = 0.0
            for k, v in item:
                if k == 10:
                    if cur_x is not None:
                        require(cur_y is not None, 'DXF 顶点缺少 Y 坐标')
                        verts.append((cur_x, cur_y, cur_b))
                    cur_x, cur_y, cur_b = number(v), None, 0.0
                elif k == 20:
                    cur_y = number(v)
                elif k == 42:
                    cur_b = number(v)
            if cur_x is not None:
                require(cur_y is not None, 'DXF 顶点缺少 Y 坐标')
                verts.append((cur_x, cur_y, cur_b))
            require(len(verts) == int(data[90]), 'DXF 点数不符')
            closed = bool(int(data.get(70, '0')) & 1)
            pts = [(verts[0][0], verts[0][1])]
            count = len(verts) if closed else len(verts) - 1
            for idx in range(count):
                x0, y0, bulge = verts[idx]
                x1, y1, _ = verts[(idx + 1) % len(verts)]
                if abs(bulge) > 1e-12:
                    pts.extend(_sample_dxf_bulge((x0, y0), (x1, y1), bulge))
                else:
                    pts.append((x1, y1))
        else:
            raise ValueError('请先展开 DXF 实体 ' + kind)
        ss = edges([(round(x, 5), round(y, 5)) for x, y in pts])
        require(ss, 'DXF 零长度实体')
        groups['CUT'].extend(ss)
    require(groups, 'DXF 缺 CUT 刀线')
    return groups['CUT'], conflicts(groups)


def flip(lines, h):
    return [tuple(sorted((x, round(h - y, 5)) for x, y in seg)) for seg in lines]


def _collinear_simplify(ring, closed=True, ang_eps=1e-7):
    pts = list(ring[:-1] if (closed and len(ring) > 1 and ring[0] == ring[-1]) else ring)
    if len(pts) < 3:
        return list(ring)
    changed = True
    while changed and len(pts) >= 3:
        changed = False
        kept = []
        m = len(pts)
        for idx, p in enumerate(pts):
            if not closed and idx in (0, m - 1):
                kept.append(p)
                continue
            prev_p = pts[(idx - 1) % m]
            next_p = pts[(idx + 1) % m]
            v1x, v1y = p[0] - prev_p[0], p[1] - prev_p[1]
            v2x, v2y = next_p[0] - p[0], next_p[1] - p[1]
            l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
            if l1 < 1e-9 or l2 < 1e-9:
                changed = True
                continue
            dot = (v1x * v2x + v1y * v2y) / (l1 * l2)
            cr = abs(v1x * v2y - v1y * v2x) / (l1 * l2)
            if dot > 0 and cr < ang_eps:
                changed = True
                continue
            kept.append(p)
        pts = kept
    return pts + [pts[0]] if (closed and pts) else pts


def _extract_polylines(segs, snap_eps=1e-4):
    """Stitch undirected segments into closed loops or open chains."""
    if not segs:
        return []
    key_pt = lambda p: (round(p[0] / snap_eps) * snap_eps, round(p[1] / snap_eps) * snap_eps)
    adj = defaultdict(list)
    used = [False] * len(segs)
    norm_segs = []
    for idx, (a, b) in enumerate(segs):
        ka, kb = key_pt(a), key_pt(b)
        norm_segs.append((ka, kb))
        adj[ka].append((idx, kb))
        adj[kb].append((idx, ka))

    chains = []
    # Start from degree != 2 endpoints first, then closed loops
    starts = [p for p, nb in adj.items() if len(nb) != 2] + list(adj.keys())
    for start in starts:
        for edge_idx, nxt in adj[start]:
            if used[edge_idx]:
                continue
            used[edge_idx] = True
            pts = [start, nxt]
            cur = nxt
            while cur != start:
                stepped = False
                for e2, nb in adj[cur]:
                    if not used[e2]:
                        used[e2] = True
                        pts.append(nb)
                        cur = nb
                        stepped = True
                        break
                if not stepped:
                    break
            closed = len(pts) >= 4 and pts[0] == pts[-1]
            chains.append((_collinear_simplify(pts, closed=closed), closed))
    return chains


def _canonical_contour_key(segs):
    chains = _extract_polylines(segs)
    canon = []
    for pts, closed in chains:
        norm_pts = [(round(x, 4), round(y, 4)) for x, y in pts]
        if closed and len(norm_pts) > 1:
            body = norm_pts[:-1]
            rots = [tuple(body[i:] + body[:i]) for i in range(len(body))]
            rev = list(reversed(body))
            rots += [tuple(rev[i:] + rev[:i]) for i in range(len(rev))]
            canon.append((True, min(rots)))
        else:
            canon.append((False, min(tuple(norm_pts), tuple(reversed(norm_pts)))))
    return tuple(sorted(canon))


def _dist_point_to_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-18:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _dense_samples(pts, max_step=0.5):
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        dist = _seg_len(a, b)
        n = max(1, int(math.ceil(dist / max_step)))
        for k in range(1, n + 1):
            t = k / n
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def _loop_area(pts):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:]))) / 2.0


def _loop_bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _directed_hausdorff(samples, target_pts, tol_mm):
    target_segs = list(zip(target_pts, target_pts[1:]))
    worst = 0.0
    for p in samples:
        best = min(_dist_point_to_seg(p, a, b) for a, b in target_segs)
        if best > worst:
            worst = best
            if worst > tol_mm:
                return worst
    return worst


def compare_geometry(segs_a, segs_b, tol_mm=0.05):
    """17-3 shape-equivalence comparator tolerant to different curve/edge discretization counts."""
    if Counter(segs_a) == Counter(segs_b):
        return {'一致': True, '最大偏差mm': 0.0, '轮廓数': [len(_extract_polylines(segs_a)), len(_extract_polylines(segs_b))], '原因': ''}
    loops_a = _extract_polylines(segs_a)
    loops_b = _extract_polylines(segs_b)
    if len(loops_a) != len(loops_b):
        return {'一致': False, '最大偏差mm': None, '轮廓数': [len(loops_a), len(loops_b)],
                '原因': f'轮廓数量不一致（{len(loops_a)} vs {len(loops_b)}，疑似漏孔、增件或重复切割）'}

    def features(loops):
        out = []
        for pts, closed in loops:
            out.append((pts, closed, _loop_bbox(pts), _polyline_len(pts), _loop_area(pts) if closed else 0.0, _dense_samples(pts)))
        return out

    fa = features(loops_a)
    fb = features(loops_b)
    used_b = set()
    max_dev = 0.0
    for idx_a, (pa, ca, ba, la, aa, sa) in enumerate(fa):
        matched_idx = None
        best_dev = None
        for idx_b, (pb, cb, bb, lb, ab, sb) in enumerate(fb):
            if idx_b in used_b or ca != cb:
                continue
            if any(abs(u - v) > tol_mm * 2.0 + 0.02 for u, v in zip(ba, bb)):
                continue
            if abs(la - lb) > max(tol_mm * 4.0, la * 0.01):
                continue
            if ca and abs(aa - ab) > max(tol_mm * max(la, 1.0), aa * 0.01):
                continue
            d1 = _directed_hausdorff(sa, pb, tol_mm)
            if d1 > tol_mm:
                continue
            d2 = _directed_hausdorff(sb, pa, tol_mm)
            dev = max(d1, d2)
            if dev <= tol_mm and (best_dev is None or dev < best_dev):
                best_dev = dev
                matched_idx = idx_b
        if matched_idx is None:
            return {'一致': False, '最大偏差mm': None, '轮廓数': [len(loops_a), len(loops_b)],
                    '原因': f'第 {idx_a + 1} 个轮廓在容差 {tol_mm:g} mm 内无等价匹配（疑似弯槽变直槽、孔位偏移或镜像错误）'}
        used_b.add(matched_idx)
        if best_dev > max_dev:
            max_dev = best_dev
    return {'一致': True, '最大偏差mm': round(max_dev, 5), '轮廓数': [len(loops_a), len(loops_b)], '原因': ''}


def mismatch(svg, dxf, tol_mm=0.05):
    _, h, cuts, _, svg_errs = svg_data(ET.parse(svg).getroot())
    actual, dxf_errs = dxf_data(dxf)
    if svg_errs or dxf_errs:
        return True
    return not compare_geometry(flip(cuts, h), actual, tol_mm=tol_mm)['一致']


def export_dxf(svg, out):
    """Produce a companion for review. Chordal approximation requires factory approval."""
    _, h, cuts, _, errors = svg_data(ET.parse(svg).getroot())
    require(cuts and not errors, '请先修复 SVG 刀线 ' + str(sorted(errors)))
    with out.open('x', encoding='ascii', newline='\n') as f:
        f.write('0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n')
        for (a, b), (c, d) in flip(cuts, h):
            f.write(f'0\nLINE\n8\nCUT\n10\n{a}\n20\n{b}\n11\n{c}\n21\n{d}\n')
        f.write('0\nENDSEC\n0\nEOF\n')


def clean_cuts(path, out):
    # Strictly same parent, single contour, same paint and metadata. Never union pieces.
    tree = ET.parse(path)
    root = tree.getroot()
    candidates = {}
    svg_data(root, candidates)
    removed = 0
    for parent in root.iter():
        seen = set()
        for e in list(parent):
            if e not in candidates or e.get('id') or e.get('data-align'):
                continue
            metadata = tuple(sorted((k, v) for k, v in e.attrib.items() if k not in
                                    ('d', 'points', 'x', 'y', 'cx', 'cy', 'rx', 'ry', 'r', 'width', 'height', 'transform')))
            key = (candidates[e], metadata)
            if key in seen:
                parent.remove(e)
                removed += 1
            seen.add(key)
    require(removed, '未发现可安全去除的同组重复刀线。交叉或局部重叠须回到母版处理')
    _, _, _, _, errors = svg_data(root)
    require(not errors, '仍有几何冲突，未写入 ' + str(sorted(errors)))
    with out.open('xb') as fp:
        tree.write(fp, encoding='utf-8', xml_declaration=True)
    return removed


def inspect_pattern_svg(path, require_pattern=True, allow_embedded_bitmap=False):
    """17-1 / 05-3 vector pattern integrity check: block embedded raster masquerading as pure vector
    and block frame-only drafts missing D13 decorative patterns, without false-flagging pure die-lines."""
    root = ET.parse(path).getroot()
    W, H, cuts, ticks, notes, records, embedded, groups, art_strokes, art_fills = _parse_svg_internal(root)
    issues = list(sorted(notes))
    if embedded and not allow_embedded_bitmap:
        issues.append(f'SVG 含嵌入位图（{len(embedded)} 处），不得冒充纯矢量纹样')
    pattern_segs = len(art_strokes) + len(art_fills) + sum(
        len(v) for k, v in groups.items() if not k.startswith(CUT_PREFIXES) and not k.startswith(OPEN_PROCESS_PREFIXES)
    )
    if require_pattern and pattern_segs == 0:
        issues.append('隐藏参考位图后仅剩外框或无内部矢量纹样，缺少 D13 关键图案曲线')
    if not require_pattern and not cuts:
        issues.append('纯刀版缺少 CUT 刀线轮廓')
    return {
        '状态': '不通过' if issues else '通过',
        '用途': '含纹样矢量稿' if require_pattern else '纯刀版',
        '画布mm': [W, H],
        '刀线段数': len(cuts),
        '纹样矢量段数': pattern_segs,
        '嵌入位图数': len(embedded),
        '问题': issues,
    }


def verify_vectorization_record(record):
    """17-1 bitmap-to-vector comparison & verification audit."""
    require(isinstance(record, dict), '17-1 矢量化记录须为对象')
    src = record.get('输入')
    require(isinstance(src, dict), '17-1 缺少输入源说明')
    src_kind = str(src.get('来源类型') or '').strip()
    require(src_kind in ('原生矢量', '03高清平面分件'), '17-1 输入须为原生矢量或 03 输出的已确认高清平面分件')
    require(src.get('带透视或实物场景') is not True, '17-1 禁止直接描摹带透视、褶皱或光影的实物照片')
    src_sha = str(src.get('输入SHA256') or '').strip()
    require(HEX64_RE.fullmatch(src_sha), '17-1 缺少有效的 64 位小写输入文件 SHA-256')
    if src.get('原始效果图SHA256'):
        require(src_sha != src['原始效果图SHA256'], '17-1 不得直接将原始场景效果图送入位图描摹')

    cands = record.get('同图对比候选')
    if src_kind == '03高清平面分件':
        require(isinstance(cands, list) and len(cands) >= 2, '17-1 位图矢量化须对同一分件做至少 2 种方案/参数同图对比')
        selected_names = []
        for c in cands:
            require(isinstance(c, dict) and str(c.get('方法') or '').strip() and str(c.get('参数') or '').strip(),
                    '17-1 每个候选须记录方法与参数')
            require(c.get('输入SHA256') == src_sha, '17-1 同图对比候选必须使用同一输入分件 SHA-256')
            if c.get('是否在线服务') is True:
                require(c.get('外发与费用已授权') is True, f'17-1 在线描摹服务「{c["方法"]}」未经外发与费用授权，禁止使用')
            if c.get('入选') is True:
                require(c.get('满足工艺与可编辑要求') is True, f'17-1 候选「{c["方法"]}」未满足工艺与可编辑要求，不得入选')
                require(str(c.get('选择理由') or '').strip() and not PENDING_RE.search(str(c.get('选择理由'))),
                        '17-1 入选方案缺少明确选择理由')
                selected_names.append(c['方法'])
        require(len(selected_names) == 1, '17-1 同图对比须明确选定 1 个优胜方案')

    chk = record.get('验收')
    require(isinstance(chk, dict), '17-1 缺少矢量化验收记录')
    require_pure = chk.get('要求纯矢量', True) is True
    require(chk.get('隐藏参考位图后纹样完整') is True, '17-1 隐藏参考位图后关键纹样缺失，退回修正')
    require(chk.get('独立选中与试改色通过') is True, '17-1 未通过独立选中路径与试改色验证')
    require(chk.get('仅有外框无内部纹样') is not True, '17-1 仅有外框缺少内部纹样，判定不通过')
    if require_pure:
        require(chk.get('含嵌入位图冒充纯矢量') is not True, '17-1 要求纯矢量时不得用嵌入位图冒充')
    return {'状态': '通过', '来源类型': src_kind, '输入SHA256': src_sha}


def audit_cdr_reopen(record):
    """05-3 CorelDRAW primary & compatibility draft reopen audit and 4-stage pattern-loss locator."""
    require(isinstance(record, dict), '05-3 CDR 复开记录须为对象')
    purpose = str(record.get('用途') or '含纹样工程稿').strip()
    require(purpose in ('含纹样工程稿', '纯刀版'), '05-3 用途须为「含纹样工程稿」或「纯刀版」')
    versions = record.get('版本复开')
    require(isinstance(versions, list) and len(versions) >= 1, '05-3 缺少主稿或兼容稿复开记录')

    issues = []
    receiver_unverified = []
    for v in versions:
        require(isinstance(v, dict), '05-3 版本复开项须为对象')
        role = str(v.get('角色') or '').strip()
        ver = str(v.get('目标版本') or '').strip()
        require(role in ('主稿', '降级兼容稿') and ver, '05-3 每份 CDR 须标明角色（主稿/降级兼容稿）与目标版本')
        if v.get('已复开') is not True:
            issues.append(f'{role}（{ver}）尚未独立复开检查')
            continue
        if v.get('页面尺寸一致') is not True:
            issues.append(f'{role}（{ver}）复开页面尺寸与规格不符')
        if v.get('可选曲线节点') is not True:
            issues.append(f'{role}（{ver}）未能选中真实可编辑曲线节点')
        if purpose == '含纹样工程稿':
            if v.get('隐藏参考位图后纹样存在') is not True:
                issues.append(f'{role}（{ver}）隐藏参考位图后纹样消失或仅剩裁片外框')
            expected_items = v.get('应含D13清单') or []
            actual_items = set(v.get('复开实见D13清单') or [])
            missing = [x for x in expected_items if x not in actual_items]
            if missing:
                issues.append(f'{role}（{ver}）缺失 D13 纹样：{missing}')
        if v.get('已在接收版本验证') is not True:
            receiver_unverified.append(f'{role}（目标 {ver}，当前仅在本机版本复开，接收版本待验证）')

    first_loss_stage = None
    if issues and purpose == '含纹样工程稿':
        stages = record.get('环节对照') or {}
        for st in ('源图', '描摹结果', '导入主稿', '降级兼容稿'):
            if st in stages and stages[st] is False:
                first_loss_stage = st
                break

    return {
        '状态': '不通过' if issues else '通过',
        '用途': purpose,
        '问题': issues,
        '首个丢失环节': first_loss_stage,
        '待验证声明': receiver_unverified,
    }

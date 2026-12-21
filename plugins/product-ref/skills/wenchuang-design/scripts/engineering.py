"""Priority 03 structural engineering, 3D modeling (06), complex food molds (06-G),
real-scale die masters (18-2), and category-specific structural audits (18-3).

Python 3.11+, standard library only. Offline geometric & rule checks never replace
factory sign-off, food-contact compliance certificates, or physical trial molding.
"""
import math
import re
from pathlib import Path

MODEL_LEVELS = ('概念展示', '正侧背视图', '可编辑白模', '材质模型', '渲染展示', '打样工程模型')
MODEL_REQUIRED_LEVELS = {'可编辑白模', '材质模型', '渲染展示', '打样工程模型'}
MODEL_3D_FORMATS = {'OBJ', 'GLB', 'STL', 'BLEND', 'FBX', 'STEP', 'STP', '3DM'}
DIM_SOURCES = ('实测', '厂图', '用户给定', '从照片推定', '未知')
MOLD_TYPES = ('硅胶软模', '硬质压制模具', '翻模母样')
UNDERCUT_STEPS = ('调整脱模方向', '柔性剥离', '模具分瓣', '糕点分件成型后组合', '经用户确认后简化造型')
REPAIR_GRADES = ('L0', 'L1', 'L2', 'L3')
PRESS_STAGES = ('闭合', '压制', '开模', '取出', '复位')
MASTER_SOURCES = ('已审核厂模', '核准实尺参数', '缺尺寸参考稿')
STRUCT_KINDS = ('书册', '礼盒', '亚克力木件', '金属件', '活动件')
PENDING_RE = re.compile(r'待核|未确认|待定|待补|待查|未知')
AGENT_ACTOR_RE = re.compile(r'^(agent|ai|bot|auto|assistant|自动|脚本|模型|系统|助手)$', re.I)
HEX64_RE = re.compile(r'^[0-9a-f]{64}$')


def require(ok, why):
    if not ok:
        raise ValueError(why)


def _num(val, label='数值'):
    require(type(val) in (int, float) and math.isfinite(val), f'{label}须为有限实数')
    return float(val)


def _pos(val, label='数值'):
    n = _num(val, label)
    require(n > 0, f'{label}须大于 0')
    return n


def _non_agent_actor(name, label='确认人'):
    s = str(name or '').strip()
    require(s and not AGENT_ACTOR_RE.fullmatch(s) and not PENDING_RE.search(s),
            f'{label}「{s}」无效，不得由 Agent 或自动脚本代替确认')
    return s


# ---------------------------------------------------------------------------
# 06-5 Offline OBJ Real-Scale Mesh Reader (P0-3 hardened)
# ---------------------------------------------------------------------------
def _tri_area(v0, v1, v2):
    ax, ay, az = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
    bx, by, bz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
    cx, cy, cz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    return math.sqrt(cx * cx + cy * cy + cz * cz) / 2.0


def _ray_tri_intersect(origin, direction, tri):
    """Möller–Trumbore ray-triangle test; returns the t parameter (>=0) or None."""
    q0, q1, q2 = tri
    edge1 = (q1[0] - q0[0], q1[1] - q0[1], q1[2] - q0[2])
    edge2 = (q2[0] - q0[0], q2[1] - q0[1], q2[2] - q0[2])
    pvec = (direction[1] * edge2[2] - direction[2] * edge2[1],
            direction[2] * edge2[0] - direction[0] * edge2[2],
            direction[0] * edge2[1] - direction[1] * edge2[0])
    det = edge1[0] * pvec[0] + edge1[1] * pvec[1] + edge1[2] * pvec[2]
    if abs(det) < 1e-16:
        return None
    inv = 1.0 / det
    tv = (origin[0] - q0[0], origin[1] - q0[1], origin[2] - q0[2])
    u = (tv[0] * pvec[0] + tv[1] * pvec[1] + tv[2] * pvec[2]) * inv
    if u < -1e-9 or u > 1 + 1e-9:
        return None
    qvec = (tv[1] * edge1[2] - tv[2] * edge1[1],
            tv[2] * edge1[0] - tv[0] * edge1[2],
            tv[0] * edge1[1] - tv[1] * edge1[0])
    v = (direction[0] * qvec[0] + direction[1] * qvec[1] + direction[2] * qvec[2]) * inv
    if v < -1e-9 or u + v > 1 + 1e-9:
        return None
    t = (edge2[0] * qvec[0] + edge2[1] * qvec[1] + edge2[2] * qvec[2]) * inv
    if t < -1e-9:
        return None
    return t


def _tri_tri_intersect(t1, t2):
    """Triangle-triangle intersection test (capped O(n²) usage, Möller–Trumbore segments).

    Returns True only for a genuine crossing with a positive-area overlap;
    coplanar or merely touching contacts return False (reported separately).
    """
    v0, v1, v2 = t1
    u0, u1, u2 = t2
    e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
    e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
    n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
    nl = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
    if nl <= 1e-12:
        return False
    d = -(n[0] * v0[0] + n[1] * v0[1] + n[2] * v0[2])
    du = [n[0] * p[0] + n[1] * p[1] + n[2] * p[2] + d for p in (u0, u1, u2)]
    if all(x > 1e-9 for x in du) or all(x < -1e-9 for x in du):
        return False

    def seg_tri(a, b, tri):
        dirx, diry, dirz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        t = _ray_tri_intersect(a, (dirx, diry, dirz), tri)
        return t is not None and t <= 1 + 1e-9

    for a, b in ((v0, v1), (v1, v2), (v2, v0)):
        if seg_tri(a, b, t2):
            return True
    for a, b in ((u0, u1), (u1, u2), (u2, u0)):
        if seg_tri(a, b, t1):
            return True
    return False


def _triangulate_polygon(pts):
    """Ear-clipping triangulation of a simple planar polygon (3D points), concave-safe.

    The naive vertex fan misrepresents concave n-gons (typical for slotted plates),
    producing out-of-polygon triangles and false self-intersection readings."""
    n = len(pts)
    if n < 3:
        return []
    if n == 3:
        return [(0, 1, 2)]
    # Newell normal -> drop dominant axis -> 2D projection
    nx = ny = nz = 0.0
    for i in range(n):
        ax, ay, az = pts[i]
        bx, by, bz = pts[(i + 1) % n]
        nx += (ay - by) * (az + bz)
        ny += (az - bz) * (ax + bx)
        nz += (ax - bx) * (ay + by)
    if abs(nz) >= abs(nx) and abs(nz) >= abs(ny):
        drop = 2
    elif abs(nx) >= abs(ny):
        drop = 0
    else:
        drop = 1
    axes = [a for a in (0, 1, 2) if a != drop]
    proj = [(p[axes[0]], p[axes[1]]) for p in pts]
    area2 = sum(proj[i][0] * proj[(i + 1) % n][1] - proj[(i + 1) % n][0] * proj[i][1] for i in range(n))
    if abs(area2) < 1e-9:
        return []
    ori = 1.0 if area2 > 0 else -1.0
    idx = list(range(n))
    tris = []

    def inside(p, a, b, c):
        d = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(d) < 1e-12:
            return False
        w0 = ((p[0] - a[0]) * (c[1] - a[1]) - (p[1] - a[1]) * (c[0] - a[0])) / d
        w1 = ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / d
        w2 = 1 - w0 - w1
        return w0 > 1e-9 and w1 > 1e-9 and w2 > 1e-9

    guard = 0
    while len(idx) > 3:
        guard += 1
        if guard > 4 * n:
            break
        m = len(idx)
        ear = None
        for i in range(m):
            a, b, c = idx[(i - 1) % m], idx[i], idx[(i + 1) % m]
            cross = ((proj[b][0] - proj[a][0]) * (proj[c][1] - proj[a][1])
                     - (proj[b][1] - proj[a][1]) * (proj[c][0] - proj[a][0]))
            if cross * ori <= 1e-12:
                continue  # reflex or collinear, not an ear
            if all(not inside(proj[p], proj[a], proj[b], proj[c]) for p in idx if p not in (a, b, c)):
                ear = i
                break
        if ear is None:
            break
        tris.append((idx[(ear - 1) % m], idx[ear], idx[(ear + 1) % m]))
        del idx[ear]
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    elif len(idx) > 3:
        for i in range(1, len(idx) - 1):
            tris.append((idx[0], idx[i], idx[i + 1]))
    return tris


def _face_tris(idxs, verts):
    """Triangulate one face (concave-safe) into original-index triples."""
    if len(idxs) == 3:
        return [tuple(idxs)]
    tris = _triangulate_polygon([verts[i] for i in idxs])
    return [tuple(idxs[k] for k in t) for t in tris]


def _parse_face_token(tok, n_verts):
    """Parse one OBJ face corner (v, v/t, v//n, v/t/n); return 0-based vertex index or None."""
    idx = str(tok).split('/')[0]
    if not idx:
        return None
    try:
        i = int(idx)
    except ValueError:
        return None
    if i == 0:
        return None
    if i > 0:
        return i - 1
    return n_verts + i


def inspect_obj_mesh(path, expected_bbox_mm=None, expected_parts=None, tol_mm=0.5,
                     require_closed=False, check_self_intersection=False, min_wall_mm=None,
                     max_full_check_faces=1200):
    """Read an OBJ mesh offline to verify real vertices, faces, mm bounding box, and object count.

    P0-3 hardening: validates face index references per OBJ rules (incl. relative negative
    indices), rejects degenerate / zero-area / duplicate faces, detects non-manifold edges,
    optionally verifies closure (manifold), triangle self-intersection, and a sampled
    minimum wall thickness along face normals (per-use, capped for large meshes).
    """
    p = Path(path)
    require(p.is_file() and p.suffix.lower() == '.obj', '需要实际存在的 OBJ 网格文件')
    verts = []
    raw_faces = []
    objects = []
    cur_obj = '默认部件'
    for raw in p.read_text('utf-8-sig', errors='replace').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split()
        tag = parts[0]
        if tag == 'v' and len(parts) >= 4:
            x, y, z = _num(float(parts[1]), 'X'), _num(float(parts[2]), 'Y'), _num(float(parts[3]), 'Z')
            verts.append((x, y, z))
        elif tag == 'f' and len(parts) >= 4:
            raw_faces.append((cur_obj, [str(t) for t in parts[1:]]))
        elif tag in ('o', 'g') and len(parts) >= 2:
            cur_obj = ' '.join(parts[1:])
            if cur_obj not in objects:
                objects.append(cur_obj)
    require(len(verts) >= 3 and raw_faces, 'OBJ 缺少有效顶点或面片（疑似空场景）')

    n = len(verts)
    issues = []
    faces = []  # list of (obj_idx, index tuple, area) for structurally valid faces
    invalid_refs = 0
    degenerate = 0
    zero_area = 0
    duplicate_faces = set()
    for fi, (obj_name, toks) in enumerate(raw_faces, 1):
        if obj_name not in objects:
            objects.append(obj_name)
        obj_idx = objects.index(obj_name)
        idxs = [_parse_face_token(t, n) for t in toks]
        if len(idxs) < 3 or any(i is None or i < 0 or i >= n for i in idxs):
            issues.append(f'面 {fi} 存在越界或无效顶点引用（OBJ 索引须为 1..{n} 或负相对索引）')
            invalid_refs += 1
            continue
        if len(set(idxs)) < 3:
            issues.append(f'面 {fi} 顶点重复引用，属退化面')
            degenerate += 1
            continue
        area = 0.0
        for j in range(1, len(idxs) - 1):
            area += _tri_area(verts[idxs[0]], verts[idxs[j]], verts[idxs[j + 1]])
        if area <= 1e-9:
            issues.append(f'面 {fi} 面积为零（共线退化），无效几何')
            zero_area += 1
            continue
        if tuple(sorted(idxs)) in duplicate_faces:
            issues.append(f'面 {fi} 与已有面完全重复')
            continue
        duplicate_faces.add(tuple(sorted(idxs)))
        faces.append((obj_idx, tuple(idxs), area))

    # Edge multiplicity: boundary (1) vs manifold (2) vs non-manifold (>2)
    edge_count = {}
    for _obj, idxs, _area in faces:
        ring = list(idxs) + [idxs[0]]
        for a, b in zip(ring, ring[1:]):
            edge = (a, b) if a < b else (b, a)
            edge_count[edge] = edge_count.get(edge, 0) + 1
    boundary = [e for e, c in edge_count.items() if c == 1]
    non_manifold = sorted({e for e, c in edge_count.items() if c > 2})
    for e in non_manifold[:10]:
        issues.append(f'边 {e} 被 {edge_count[e]} 个面共享，属非流形结构')
    if require_closed and boundary:
        issues.append(f'网格未闭合：存在 {len(boundary)} 条边界边（如边 {sorted(boundary)[0]}），按用途须闭合实体')

    # Self-intersection (per-use, capped, per-part: cross-object assembly contact is not self-intersection)
    tri_faces = []
    if check_self_intersection and len(faces) <= max_full_check_faces:
        for _obj, idxs, _a in faces:
            tri_faces.append(_face_tris(idxs, verts))
        flat = []
        for fi, (_obj, idxs, _a) in enumerate(faces):
            for tri in tri_faces[fi]:
                flat.append((fi, faces[fi][0], tuple(verts[i] for i in tri)))
        found = set()
        for i in range(len(flat)):
            for j in range(i + 1, len(flat)):
                fi, oi, t1 = flat[i]
                fj, oj, t2 = flat[j]
                if oi != oj:
                    continue  # 跨件装配接触不计自交，自交仅在部件内检查
                shared = set(t1) & set(t2)
                if shared:
                    continue
                if _tri_tri_intersect(t1, t2):
                    found.add(tuple(sorted((fi + 1, fj + 1))))
                    if len(found) >= 5:
                        break
            if len(found) >= 5:
                break
        for a, b in sorted(found):
            issues.append(f'面 {a} 与面 {b} 存在自交')
    elif check_self_intersection and len(faces) > max_full_check_faces:
        issues.append(f'网格面数 {len(faces)} 超过自动自交检查上限 {max_full_check_faces}，须专用工具实测自交')

    # Sampled minimum wall thickness along outward face normals (per-use, capped, per-part)
    wall_mm = None
    if min_wall_mm is not None and require_closed and not boundary and faces:
        if len(faces) <= max_full_check_faces:
            cand = []
            for fi, (obj_i, idxs, _a) in enumerate(faces):
                tris = _face_tris(idxs, verts)
                for tri in tris:
                    a, b, c = (verts[i] for i in tri)
                    cx = (a[0] + b[0] + c[0]) / 3.0
                    cy = (a[1] + b[1] + c[1]) / 3.0
                    cz = (a[2] + b[2] + c[2]) / 3.0
                    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                    nrm = (ab[1] * ac[2] - ab[2] * ac[1],
                           ab[2] * ac[0] - ab[0] * ac[2],
                           ab[0] * ac[1] - ab[1] * ac[0])
                    nl = math.sqrt(nrm[0] * nrm[0] + nrm[1] * nrm[1] + nrm[2] * nrm[2])
                    if nl <= 1e-12:
                        continue
                    dirn = (nrm[0] / nl, nrm[1] / nl, nrm[2] / nl)
                    best = None
                    for fj, (obj_j, jdxs, _b) in enumerate(faces):
                        if fj == fi or obj_j != obj_i:
                            continue
                        for h0i, h1i, h2i in _face_tris(jdxs, verts):
                            h0, h1, h2 = verts[h0i], verts[h1i], verts[h2i]
                            he1 = (h1[0] - h0[0], h1[1] - h0[1], h1[2] - h0[2])
                            he2 = (h2[0] - h0[0], h2[1] - h0[1], h2[2] - h0[2])
                            hn = (he1[1] * he2[2] - he1[2] * he2[1],
                                  he1[2] * he2[0] - he1[0] * he2[2],
                                  he1[0] * he2[1] - he1[1] * he2[0])
                            hnl = math.sqrt(hn[0] * hn[0] + hn[1] * hn[1] + hn[2] * hn[2])
                            if hnl <= 1e-12:
                                continue
                            # 仅统计对向（法向近平行，余弦 ≥ 0.99）命中：壁厚须在近似平行的
                            # 对向面之间量取，斜向命中是棱边/转角特征距离，不是壁厚。
                            align = abs(dirn[0] * hn[0] + dirn[1] * hn[1] + dirn[2] * hn[2]) / hnl
                            if align < 0.99:
                                continue
                            t2 = (h0, h1, h2)
                            t = _ray_tri_intersect((cx, cy, cz), dirn, t2)
                            if t is not None and t > 1e-6 and (best is None or t < best):
                                best = t
                    if best is not None:
                        cand.append(best)
            if cand:
                wall_mm = round(min(cand), 4)
                if wall_mm + 1e-6 < float(min_wall_mm):
                    issues.append(f'实测最小壁厚约 {wall_mm:g} mm，低于要求 {float(min_wall_mm):g} mm')
            else:
                wall_mm = None
                issues.append('无法在闭合网格内测得壁厚，须人工或专用工具实测')
        else:
            issues.append(f'网格面数超过 {max_full_check_faces}，壁厚须专用工具实测')

    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    bbox = [round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4), round(max(zs) - min(zs), 4)]
    require(max(bbox) > 0, 'OBJ 包围盒退化为零')
    part_count = max(1, len(objects))
    if expected_bbox_mm is not None:
        require(len(expected_bbox_mm) == 3, '期望包围盒须为 [长, 宽, 高] 毫米数组')
        for axis, actual, exp in zip(('X', 'Y', 'Z'), bbox, expected_bbox_mm):
            if abs(actual - float(exp)) > tol_mm:
                issues.append(f'{axis} 轴实测 {actual:g} mm 与目标 {float(exp):g} mm 偏差超出 {tol_mm:g} mm')
    if expected_parts is not None and part_count < int(expected_parts):
        issues.append(f'OBJ 独立对象数 {part_count} 少于预期部件数 {int(expected_parts)}')
    return {
        '状态': '不通过' if issues else '通过',
        '顶点数': len(verts),
        '面数': len(faces),
        '越界面引用数': invalid_refs,
        '退化面数': degenerate,
        '零面积面数': zero_area,
        '部件数': part_count,
        '对象列表': sorted(objects),
        '包围尺寸mm': bbox,
        '边界边数': len(boundary),
        '非流形边数': len(non_manifold),
        '实测最小壁厚mm': wall_mm,
        '问题': issues,
    }


# ---------------------------------------------------------------------------
# 06-1 .. 06-5 General Modeling Delivery & Movable Kinematics Verification
# ---------------------------------------------------------------------------
def verify_movable_kinematics(spec):
    """06-5 & 18-3: verify full-stroke motion envelope, clearance, and limit stops (e.g. sliding ruler)."""
    require(isinstance(spec, dict), '活动件运动校验须为对象')
    target_stroke = _pos(spec.get('目标行程mm'), '目标行程mm')
    limits = spec.get('限位范围mm')
    require(isinstance(limits, (list, tuple)) and len(limits) == 2, '限位范围mm 须为 [起点, 终点]')
    lo, hi = _num(limits[0], '限位起点'), _num(limits[1], '限位终点')
    require(hi > lo, '限位终点须大于起点')
    actual_stroke = round(hi - lo, 4)

    issues = []
    if actual_stroke + 1e-6 < target_stroke:
        issues.append(f'实测全行程 {actual_stroke:g} mm 未达到预定行程 {target_stroke:g} mm')

    samples = spec.get('全行程采样')
    if not isinstance(samples, list) or len(samples) < 3:
        issues.append('全行程核验至少须包含起点、中段、终点 3 处采样')
    else:
        positions = []
        for idx, s in enumerate(samples):
            if not isinstance(s, dict):
                issues.append(f'第 {idx + 1} 处行程采样结构无效')
                continue
            pos = _num(s.get('位置mm'), '采样位置mm')
            positions.append(pos)
            clr = _num(s.get('最小间隙mm'), '最小间隙mm')
            if s.get('发生干涉') is True or clr <= 0:
                issues.append(f'行程位置 {pos:g} mm 处存在干涉或间隙不足（{clr:g} mm）')
        if positions and (min(positions) > lo + 0.05 or max(positions) < hi - 0.05):
            issues.append(f'采样范围 [{min(positions):g}, {max(positions):g}] 未覆盖完整行程 [{lo:g}, {hi:g}]')

    slot_w = spec.get('滑槽宽mm')
    pin_d = spec.get('滑销径mm')
    if slot_w is not None and pin_d is not None:
        sw, pd = _pos(slot_w, '滑槽宽mm'), _pos(pin_d, '滑销径mm')
        if sw <= pd:
            issues.append(f'滑槽宽 {sw:g} mm 不大于滑销径 {pd:g} mm，必然卡死')

    outer_len = spec.get('成品外廓长mm')
    scale_span = spec.get('有效量程mm')
    if outer_len is not None and scale_span is not None:
        ol, ss = _pos(outer_len, '成品外廓长mm'), _pos(scale_span, '有效量程mm')
        if ss >= ol:
            issues.append(f'有效量程 {ss:g} mm 不小于成品外廓长 {ol:g} mm（如 20 cm 量程与 155 mm 尺身冲突），请先核定外廓与量程')

    return {
        '状态': '不通过' if issues else '通过',
        '实测行程mm': actual_stroke,
        '目标行程mm': target_stroke,
        '问题': issues,
    }


def verify_model_delivery(record):
    """06-1..06-5 general 3D modeling acceptance check."""
    require(isinstance(record, dict), '06 建模核验记录须为对象')
    targets = record.get('交付目标')
    require(isinstance(targets, list) and len(targets) >= 1 and all(t in MODEL_LEVELS for t in targets),
            '06-1 交付目标须从标准 6 类成果级别中选择')
    target_formats = {str(x).upper() for x in (record.get('约定格式') or [])}
    need_model = bool(MODEL_REQUIRED_LEVELS & set(targets)) or bool(MODEL_3D_FORMATS & target_formats)
    is_production = '打样工程模型' in targets

    delivered_types = set(record.get('实际交付类型') or [])
    delivered_files = record.get('实际交付文件') or []
    issues = []

    if need_model:
        if delivered_types <= {'概念展示', '正侧背视图', '三视图'} and not delivered_files:
            issues.append('06-1 / 06-5 已确认交付三维模型，禁止因结构复杂或圆润退化为仅交三视图')
        if not delivered_files:
            issues.append('06-5 缺少可复开的三维模型文件')

    # 06-2 parts list & dimension provenance
    parts = record.get('部件清单') or []
    if need_model and not parts:
        issues.append('06-2 缺少三维部件清单（须记录基准尺寸、方向、连接关系与数据来源）')
    for part in parts:
        if not isinstance(part, dict):
            issues.append('06-2 部件清单项须为对象')
            continue
        src = str(part.get('尺寸来源') or '').strip()
        if src not in DIM_SOURCES:
            issues.append(f'06-2 部件「{part.get("名称")}」缺少规范尺寸来源标注')
        elif is_production and src in ('从照片推定', '未知'):
            issues.append(f'06-2 部件「{part.get("名称")}」关键实尺来源为「{src}」，未核定前不得发生产稿')

    # 06-3 & 06-5 reopened model check
    reopen = record.get('复开核验')
    if need_model:
        if not isinstance(reopen, dict):
            issues.append('06-5 缺少独立导入/复开核验记录')
        else:
            unit = str(reopen.get('单位') or '').strip().lower()
            if unit != 'mm':
                issues.append(f'06-5 模型单位为「{unit or "空"}」，须统一为毫米（mm）')
            if reopen.get('独立打开完整') is not True:
                issues.append('06-5 模型独立打开存在缺部件、空场景或丢链接')
            if reopen.get('实测部件数', 0) < len(parts):
                issues.append(f'06-5 复开实测部件数（{reopen.get("实测部件数", 0)}）少于清单部件数（{len(parts)}）')
            if {'STEP', 'STP', '3DM'} & target_formats and reopen.get('为真实工程实体') is not True:
                issues.append('06-3 要求工程实体时禁止以改名网格或渲染图冒充 STEP/3DM')
            if reopen.get('存在真实几何起伏') is False:
                issues.append('06-2 / 06-G 应有立体结构仅存在于贴图，关闭贴图后几何缺失')

    # Movable part check if applicable
    kin = record.get('活动件核验')
    kin_res = None
    if kin is not None:
        kin_res = verify_movable_kinematics(kin)
        if kin_res['状态'] != '通过':
            issues.extend(kin_res['问题'])

    # Separate digital / factory / physical trial statuses
    status_sep = {
        '数字检查': '通过' if not issues else '不通过',
        '工厂回签': '已回签' if record.get('工厂回签') is True else '待工厂回签',
        '实物试样': '已试样通过' if record.get('实物试样通过') is True else '待实物试样',
    }
    if record.get('声称实物合格') is True and record.get('实物试样通过') is not True:
        issues.append('06-5 禁止把数字检查写成实物试样通过')

    return {
        '状态': '不通过' if issues else '通过',
        '需要三维模型': need_model,
        '问题': issues,
        '活动件结果': kin_res,
        '分项验收状态': status_sep,
    }


# ---------------------------------------------------------------------------
# 06-G-1 .. 06-G-7 Complex Food Mold Engineering
# ---------------------------------------------------------------------------
def route_food_mold(spec):
    """06-G-1 automatic routing among 硅胶软模 / 硬质压制模具 / 翻模母样 without guessing."""
    require(isinstance(spec, dict), '06-G-1 食品模具需求须为对象')
    factory_req = str(spec.get('工厂收件要求') or '').strip()
    forming = str(spec.get('成型方式') or '').strip()
    demold = str(spec.get('脱模方式') or '').strip()
    force_cavity = spec.get('要求交付阴模')

    conflicts = []
    missing = []
    if factory_req == '仅收母样翻模' and force_cavity is True:
        conflicts.append('工厂仅收母样翻模，但需求同时勾选强制交付阴模，请先确认收件边界')
    if factory_req == '接收软模阴模' and demold == '刚性单向退出':
        conflicts.append('收件要求为硅胶软模阴模，但脱模方式填为刚性单向退出，请核对工艺')
    if conflicts:
        return {'状态': '有冲突', '模具类型': None, '跳过去底加壳': None, '冲突项': conflicts, '缺失项': []}

    if factory_req == '仅收母样翻模':
        return {
            '状态': '已判定',
            '模具类型': '翻模母样',
            '跳过去底加壳': True,
            '依据': '工厂负责翻模且仅收正形母样，即使最终为软模亦按母样交付并跳过去底加壳',
            '推荐交付': ['完整正形', '带底座/定位/补偿母样版', 'D08 视图截面', 'D11 参数表', 'D13 纹样浮雕对照'],
        }
    if factory_req == '接收软模阴模' or demold == '柔性剥离':
        return {
            '状态': '已判定',
            '模具类型': '硅胶软模',
            '跳过去底加壳': False,
            '依据': '需交付柔性剥离软模阴模，首选去底加壳路线，窄槽外壁自交时切模坯布尔开放型腔路线',
            '候选工艺路线': ['去底加壳（首选）', '完整正形模坯差集开放型腔（自交备选）'],
            '推荐交付': ['完整正形', '单腔软模阴模（含模口与支撑）', 'D08 叠合剖面与厚度图', 'D11 参数表', 'D12 试模与食品接触证明待办'],
        }
    if factory_req == '接收硬质压制模具' or forming == '压制' or demold in ('刚性单向退出', '分瓣退出'):
        return {
            '状态': '已判定',
            '模具类型': '硬质压制模具',
            '跳过去底加壳': True,
            '依据': '需按设备压制与刚性/分瓣退出要求交付模腔、压头与定位/顶出件，不可仅交空壳',
            '推荐交付': ['完整正形', '模腔+压头+定位/分瓣装配', '五阶段开合行程核验', 'D11 设备接口与间隙表'],
        }

    if not factory_req:
        missing.append('工厂收件要求（仅收母样翻模 / 接收软模阴模 / 接收硬质压制模具）')
    if not forming:
        missing.append('食品成型方式（压制 / 灌注 / 手工填压）')
    if not demold:
        missing.append('脱模方式（柔性剥离 / 刚性单向退出 / 分瓣退出）')
    return {
        '状态': '待确认',
        '模具类型': None,
        '跳过去底加壳': None,
        '冲突项': [],
        '缺失项': missing,
        '说明': '条件不足，禁止凭参考效果图猜定模具工艺，请补齐上述决定性信息后再选工具',
    }


def verify_white_model_06_g_3(record):
    """06-G-3 external image-to-3D intake, L1/L2/L3 repair grading, and version-bound white-model sign-off."""
    require(isinstance(record, dict), '06-G-3 缺少外部模型接收与白模验收记录')
    grade = str(record.get('修复等级') or '').strip()
    require(grade in REPAIR_GRADES, '06-G-3 修复等级须为 L0、L1、L2 或 L3')

    issues = []
    if record.get('保留原件') is not True:
        issues.append('06-G-3 须保留外部导出原件并在独立 BLEND 副本中修复')
    if record.get('已校正实尺与应用缩放') is not True:
        issues.append('06-G-3 须在副本校正方向、原点、实尺并应用缩放')
    if record.get('关闭贴图白模对照') is not True:
        issues.append('06-G-3 须关闭材质与贴图出灰模，提交同角度、四视图、截面与异常标红对照')

    cur_sha = str(record.get('当前白模SHA256') or '').strip()
    conf_sha = str(record.get('用户确认白模SHA256') or '').strip()
    if not HEX64_RE.fullmatch(cur_sha):
        issues.append('06-G-3 缺少当前白模 64 位小写 SHA-256 摘要')

    if grade == 'L3':
        if record.get('已暂停制模') is not True:
            issues.append('06-G-3 判定为 L3 整体结构严重偏离（如屋顶层数错误），必须暂停制模')
        if record.get('已提供修正版参考图') is not True:
            issues.append('06-G-3 L3 退回须提供针对错误的修正版参考图供用户重新图生模型')
        issues.append('06-G-3 L3 严重偏离尚未重新生成并完成新版白模验收，禁止沿用旧版白模确认进入制模')
        return {'状态': '退回重生成', '修复等级': grade, '可进入制模': False, '问题': issues}

    if grade == 'L2':
        if record.get('已标红差异并提局部补模方案') is not True:
            issues.append('06-G-3 L2 局部造型缺失（如瓦片仅在贴图）须先标红并提出局部补模方案')
        if record.get('用户同意局部补模') is not True:
            issues.append('06-G-3 L2 局部补模未经用户同意不得直接改形')
        if record.get('关闭材质后具备真实几何起伏') is not True:
            issues.append('06-G-3 L2 修复复验失败：关闭材质后仍无真实几何起伏，不得放行')

    if grade == 'L1':
        if record.get('基础修复不改外观尺寸与分件') is not True or record.get('修复前后已复核') is not True:
            issues.append('06-G-3 L1 基础网格自动修复须证实外观、尺寸及分件不变并留复核记录')

    if record.get('用户已确认该版白模') is not True:
        issues.append('06-G-3 尚未取得用户对当前版本白模的明确确认，不得进入制模副本')
    else:
        try:
            _non_agent_actor(record.get('白模确认人'), '白模确认人')
        except ValueError as exc:
            issues.append(str(exc))
        if conf_sha != cur_sha:
            issues.append('06-G-3 用户确认的白模版本摘要与当前白模不一致，禁止沿用旧版确认')

    return {
        '状态': '通过' if not issues else '不通过',
        '修复等级': grade,
        '可进入制模': not issues,
        '问题': issues,
    }


def verify_undercut_06_g_2(record):
    """06-G-2 undercut evaluation order, mold-split vs food-split distinction, and shape-change gate."""
    require(isinstance(record, dict), '06-G-2 缺少倒扣分析与处理记录')
    issues = []
    if record.get('已按退出方向核倒扣') is not True:
        issues.append('06-G-2 须沿实际退出方向检查遮挡、卡模位置与关键截面')

    if record.get('将模具分瓣当作糕点分件') is True:
        issues.append('06-G-2 严禁把模具分瓣当成糕点分件，两者须分开说明')
    if record.get('拆分糕点成型') is True and record.get('用户同意拆分糕点') is not True:
        issues.append('06-G-2 模具分瓣不自动授权拆分糕点，糕点分件成型须经用户明确确认')

    if record.get('存在倒扣') is True:
        chosen = str(record.get('选用路线') or '').strip()
        if chosen not in UNDERCUT_STEPS:
            issues.append('06-G-2 存在倒扣时须从 5 级处理路线中明确选用路线')
        else:
            idx = UNDERCUT_STEPS.index(chosen)
            excl = record.get('前序路线排除理由') or {}
            for prev_step in UNDERCUT_STEPS[:idx]:
                reason = str(excl.get(prev_step) or '').strip()
                if not reason or PENDING_RE.search(reason):
                    issues.append(f'06-G-2 选用「{chosen}」前缺少对高优先路线「{prev_step}」的排除理由')

        if record.get('涉及改形或简化造型') is True or chosen == '经用户确认后简化造型':
            for flag, msg in (
                ('独立预览副本', '06-G-2 改形须先在独立预览副本展示'),
                ('卡模位置标红图', '06-G-2 改形缺少卡模位置标红图'),
                ('修改前后同角度对比', '06-G-2 改形缺少修改前后同角度对比'),
                ('用户明确同意改形', '06-G-2 未经用户明确同意不得削平翘檐或简化正式造型'),
            ):
                if record.get(flag) is not True:
                    issues.append(msg)
            if record.get('用户明确同意改形') is True:
                try:
                    _non_agent_actor(record.get('改形确认人'), '改形确认人')
                except ValueError as exc:
                    issues.append(str(exc))
                if not HEX64_RE.fullmatch(str(record.get('改形确认版本SHA256') or '').strip()):
                    issues.append('06-G-2 改形确认缺少绑定的模型版本 SHA-256')

    return {'状态': '不通过' if issues else '通过', '问题': issues}


def verify_food_mold_delivery(record):
    """06-G-1..06-G-7 full food mold engineering verification (净乐宫/大坝 two routes, hard press, master pattern)."""
    require(isinstance(record, dict), '06-G 食品模具核验记录须为对象')
    mold_type = str(record.get('模具类型') or '').strip()
    require(mold_type in MOLD_TYPES, '06-G 模具类型须为 硅胶软模、硬质压制模具 或 翻模母样')

    wm = verify_white_model_06_g_3(record.get('白模验收') or {})
    uc = verify_undercut_06_g_2(record.get('倒扣处理') or {})
    issues = list(wm['问题']) + list(uc['问题'])

    spec = record.get('模具工程')
    require(isinstance(spec, dict), '06-G 缺少模具工程核验数据')
    if spec.get('保留完整正形') is not True:
        issues.append('06-G 所有路线均须完整保留核准正形，在独立制模副本中加工')

    if mold_type == '硅胶软模':
        route_name = str(spec.get('工艺路线') or '').strip()
        if route_name not in ('去底加壳', '模坯差集开放型腔'):
            issues.append('06-G-4 硅胶软模工艺路线须标明「去底加壳」或「模坯差集开放型腔」')
        if route_name == '去底加壳':
            if spec.get('外壁自交') is True:
                issues.append('06-G-4 去底加壳外壁存在自交（如大坝窄槽），未消除前不得放行，请改用「模坯差集开放型腔」路线')
            if spec.get('已实测最薄壁厚') is not True or _num(spec.get('最薄壁厚mm', 0), '最薄壁厚mm') <= 0:
                issues.append('06-G-4 厚度须实测，禁止仅按 Solidify 设定值直接放行')
            if spec.get('模壁闭合') is not True or spec.get('进料口畅通') is not True:
                issues.append('06-G-4 开口壳模须核对模壁闭合与进料口畅通')
        elif route_name == '模坯差集开放型腔':
            if spec.get('布尔后重验型腔开口与倒扣') is not True:
                issues.append('06-G-4 禁止将布尔差集结果直接标为可生产模具，须重验型腔、开口及倒扣')
            if spec.get('外壁自交') is True:
                issues.append('06-G-4 模坯差集结果仍存在自交，须修复后复验')
        if spec.get('多腔排布') is True and spec.get('已先验单腔') is not True:
            issues.append('06-G-4 须先验证单腔，再按需求排多腔')
        if spec.get('标注柔性剥离已实测') is True and record.get('实物试模通过') is not True:
            issues.append('06-G-4 柔性变形未经实物试模只能标「示意」，不得标为已实测通过')

    elif mold_type == '硬质压制模具':
        for req_part, label in (('含模腔', '模腔'), ('含压头', '配套压头'), ('含定位结构', '定位结构')):
            if spec.get(req_part) is not True:
                issues.append(f'06-G-5 硬质压制模具缺少{label}（不得仅交空壳）')
        if spec.get('套用未验证软模壁厚或预设收缩率') is True:
            issues.append('06-G-5 禁止用未验证软模壁厚或预设收缩率替代硬模参数')
        stages = spec.get('全行程校验') or {}
        for st in PRESS_STAGES:
            if stages.get(st) is not True:
                issues.append(f'06-G-5 硬质压制模具缺少或未通过「{st}」阶段行程与干涉校验')
        if spec.get('设备接口与间隙参数齐备') is not True and record.get('声称可投产') is True:
            issues.append('06-G-5 设备接口、允许间隙或材料参数缺失时限概念装配，不得声称可投产')

    elif mold_type == '翻模母样':
        if spec.get('执行了去底或加壳') is True or spec.get('保留原始底面') is not True:
            issues.append('06-G-6 仅交翻模母样时禁止去底或加壳，须完整保留原始底面')
        if spec.get('存在重复补偿') is True:
            issues.append('06-G-6 检测到设计与厂方重复叠加收缩补偿，须明确单一补偿责任方')
        owner = str(spec.get('补偿责任方') or '').strip()
        if not owner or PENDING_RE.search(owner):
            issues.append('06-G-6 须明确记录收缩补偿责任方以避免重复补偿')
        for flag, msg in (('几何闭合', '06-G-6 母样网格未闭合'), ('文字朝向已核对', '06-G-6 母样未核对成型面文字正反朝向')):
            if spec.get(flag) is not True:
                issues.append(msg)

    # 06-G-7 delivery, compensation change invalidation & food-contact boundary
    if spec.get('厂方更改补偿') is True and spec.get('更改补偿后已重验关联尺寸腔距与视图') is not True:
        issues.append('06-G-7 厂方更改补偿后须重验关联尺寸、腔距与视图')

    if record.get('把数字检查写成实物试模通过') is True:
        issues.append('06-G-7 数字检查与实物试模须分列，严禁把数字检查写成实物试模通过')

    food_contact_ok = record.get('食品接触材料证明已核实') is True
    trial_ok = record.get('实物试模通过') is True
    if record.get('声称可投产') is True:
        if not food_contact_ok:
            issues.append('06-G-7 缺少食品接触材料适用工况与合规证明（如 GB 4806.16-2025 厂方检测），不得声称可投产')
        if not trial_ok:
            issues.append('06-G-7 缺少实际食品充填与脱模实物试模回签，当前仅可标试制候选，不得声称可投产')

    return {
        '状态': '不通过' if issues else '通过',
        '模具类型': mold_type,
        '生产放行状态': '可进入生产（需附厂方签样）' if (not issues and food_contact_ok and trial_ok) else '试制候选（未完成食品接触证明或实物试模）',
        '分项记录': {
            '白模验收': wm['状态'],
            '倒扣处理': uc['状态'],
            '数字工程核验': '通过' if not issues else '不通过',
            '食品接触材料核验': '已核实' if food_contact_ok else '待核实（不可凭材料名推定）',
            '实物试模回签': '已通过' if trial_ok else '待实物试模',
        },
        '问题': issues,
    }


# ---------------------------------------------------------------------------
# 18-2 Real-Scale Die Master Verification
# ---------------------------------------------------------------------------
def verify_real_scale_master(record):
    """18-2 real-scale 1:1 die master verification separating production cut vs annotated review drafts."""
    require(isinstance(record, dict), '18-2 实尺母版核验记录须为对象')
    src = str(record.get('来源依据') or '').strip()
    require(src in MASTER_SOURCES, '18-2 来源依据须为「已审核厂模」「核准实尺参数」或「缺尺寸参考稿」')

    issues = []
    if record.get('厂方指定必须用原模') is True:
        if record.get('已取得原模') is not True:
            issues.append('18-2 厂方指定必须使用原模，未取得原模前暂停生产放行')
        if record.get('替换了原模结构') is True:
            issues.append('18-2 禁止擅自替换厂方指定原模结构')

    files = record.get('分角色文件') or {}
    if src == '缺尺寸参考稿':
        if record.get('标明参考稿') is not True:
            issues.append('18-2 缺尺寸或厂模的参考稿必须显式标注参考稿标识')
        if record.get('请求生产放行') is True:
            issues.append('18-2 缺厂模或核准实尺参数，暂停生产放行')
        return {'状态': '不通过' if issues else '仅参考稿放行', '允许生产放行': False, '问题': issues}

    for role in ('纯刀线', '带尺寸审核图', '画面套版', '生产出片文件'):
        if not str(files.get(role) or '').strip():
            issues.append(f'18-2 缺少「{role}」分角色文件记录')
    if record.get('出片含尺寸或说明线') is True:
        issues.append('18-2 生产出片文件混入尺寸或说明线，须分离加工层与说明层')
    if record.get('比例1比1核对') is not True:
        issues.append('18-2 未完成 1:1 毫米实尺核对')

    return {'状态': '不通过' if issues else '通过', '允许生产放行': not issues, '问题': issues}


# ---------------------------------------------------------------------------
# 18-3 Category-Specific Structural Engineering Audits
# ---------------------------------------------------------------------------
def verify_structural_18_3(kind, spec):
    """18-3 structural audits for 书册 / 礼盒 / 亚克力木件 / 金属件 / 活动件."""
    require(kind in STRUCT_KINDS, f'18-3 不支持的专项品类：{kind}（支持 {STRUCT_KINDS}）')
    require(isinstance(spec, dict), '18-3 专项复核参数须为对象')
    issues = []
    pending = []

    basis = str(spec.get('厂方依据') or '').strip()
    has_factory_basis = bool(basis and not PENDING_RE.search(basis))
    if not has_factory_basis:
        pending.append('缺少可靠厂方加工参数与公差依据，当前仅作结构预检，不得声称可量产')
        if spec.get('声称可量产') is True:
            issues.append('18-3 无可靠厂方参数时不得声称实物可量产')

    if kind == '书册':
        if spec.get('页序连续') is not True:
            issues.append('18-3 书册页序不连续或倒页')
        if spec.get('保留空白页') is not True:
            issues.append('18-3 书册未按口径保留空白页')
        page_w = _pos(spec.get('单页成品宽mm'), '单页成品宽mm')
        cover_w = _pos(spec.get('封面展开宽mm'), '封面展开宽mm')
        spine = spec.get('书脊宽mm')
        if spine is None or spine == '':
            pending.append('书脊宽待工厂按纸重与装订方式核定')
            if spec.get('声称可量产') is True:
                issues.append('18-3 书脊宽未核定，不得声称可量产')
        else:
            sp = _num(spine, '书脊宽mm')
            require(sp >= 0, '书脊宽mm 不能为负')
            expected_cover = 2 * page_w + sp
            if abs(cover_w - expected_cover) > 0.5:
                issues.append(f'18-3 封面展开宽 {cover_w:g} mm 与 2×单页宽+书脊（{expected_cover:g} mm）不符')
        if _num(spec.get('装订边安全区mm', 0), '装订边安全区mm') < _num(spec.get('最小装订安全区mm', 5), '最小装订安全区mm'):
            issues.append('18-3 装订边安全区不足，存在裁切或装订吃字风险')

    elif kind == '礼盒':
        out_w, out_h = _pos(spec.get('外径宽mm'), '外径宽mm'), _pos(spec.get('外径高mm'), '外径高mm')
        in_w, in_h = _pos(spec.get('内径宽mm'), '内径宽mm'), _pos(spec.get('内径高mm'), '内径高mm')
        board_t = _pos(spec.get('灰板厚mm'), '灰板厚mm')
        if out_w < in_w + 2 * board_t - 0.1 or out_h < in_h + 2 * board_t - 0.1:
            issues.append('18-3 礼盒内外径与灰板厚关系冲突（外径不足以容纳内径+双倍板厚）')
        if spec.get('含磁铁') is True and spec.get('磁铁与包边避让核对') is not True:
            issues.append('18-3 磁吸礼盒未完成磁铁位置与包边避让核对')
        slots = spec.get('内衬槽') or []
        for slot in slots:
            sname = slot.get('名称', '未命名槽')
            slot_d = _pos(slot.get('槽径或宽mm'), f'{sname}槽径或宽mm')
            part_d = _pos(slot.get('部件实尺mm'), f'{sname}部件实尺mm')
            gap = _num(slot.get('最小间隙mm', 0.5), '最小间隙mm')
            if slot_d < part_d + gap - 1e-6:
                issues.append(f'18-3 礼盒内衬槽「{sname}」尺寸 {slot_d:g} mm 无法容纳实尺 {part_d:g} mm 部件（含间隙 {gap:g} mm）')
            slot_depth = _pos(slot.get('槽深mm'), f'{sname}槽深mm')
            part_t = _pos(slot.get('部件厚mm'), f'{sname}部件厚mm')
            if slot_depth < part_t:
                issues.append(f'18-3 内衬槽「{sname}」槽深 {slot_depth:g} mm 浅于部件厚度 {part_t:g} mm')
            if slot.get('有取件余量或指扣位') is not True:
                issues.append(f'18-3 内衬槽「{sname}」缺少取件余量或指扣位')

    elif kind == '亚克力木件':
        if spec.get('板厚为实测值') is not True:
            issues.append('18-3 亚克力/木件插槽须按实测板厚核算，不得仅凭标称厚度定槽宽')
        t_real = _pos(spec.get('实测板厚mm'), '实测板厚mm')
        kerf = _num(spec.get('割缝补偿mm', 0.0), '割缝补偿mm')
        slot_w = _pos(spec.get('插槽宽mm'), '插槽宽mm')
        fit_tol = _pos(spec.get('允许配合公差mm', 0.2), '允许配合公差mm')
        effective = slot_w + kerf
        if abs(effective - t_real) > fit_tol:
            issues.append(f'18-3 有效槽宽 {effective:g} mm（槽宽 {slot_w:g} + 割缝 {kerf:g}）与实测板厚 {t_real:g} mm 偏差超出 ±{fit_tol:g} mm')

    elif kind == '金属件':
        line_w = _pos(spec.get('金属线宽mm'), '金属线宽mm')
        fill_w = _pos(spec.get('填色窄处mm'), '填色窄处mm')
        min_line = _pos(spec.get('厂方最小线宽mm', 0.2), '厂方最小线宽mm')
        min_fill = _pos(spec.get('厂方最小填色宽mm', 0.3), '厂方最小填色宽mm')
        if line_w < min_line:
            issues.append(f'18-3 金属线宽 {line_w:g} mm 小于允许下限 {min_line:g} mm')
        if fill_w < min_fill:
            issues.append(f'18-3 金属填色窄处 {fill_w:g} mm 小于允许下限 {min_fill:g} mm')
        if spec.get('有挂孔') is True and _pos(spec.get('挂孔边距mm'), '挂孔边距mm') < _pos(spec.get('最小挂孔边距mm', 1.2), '最小挂孔边距mm'):
            issues.append('18-3 金属件挂孔边距不足，存在断耳风险')
        if spec.get('含背磁') is True and spec.get('背磁位核对') is not True:
            issues.append('18-3 金属件未完成背磁位尺寸与凹槽核对')

    elif kind == '活动件':
        kin = verify_movable_kinematics(spec)
        if kin['状态'] != '通过':
            issues.extend(kin['问题'])

    return {
        '状态': '不通过' if issues else ('待核厂方参数' if pending else '通过'),
        '品类': kind,
        '问题': issues,
        '待核项': pending,
    }

#!/usr/bin/env python3
"""Audit WED wall polygons used for ToEE depth-art / clipping meshes.

Reports over-occlusion (floor-covering curtains and slivers) caused by treating
flag bit 1 as HoveringWall, versus the correct bit 2. Can also rewrite clipping
meshes and paint overlay images.

    python3 audit_wed_occlusion.py --game <IE install> [--prefix I2] \\
        --out /tmp/occlusion-audit [--write-clipping] [--overlays AR1001,AR1000]

During conversion, convert() calls warn_converted_walls() so leftover
zero-triangle or sliver outlines show up in the convert log.
"""
from __future__ import annotations

import argparse, json, os, sys
from collections import Counter

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

import iefs
from ieformats import (
    WED_COVER_ANIMATIONS, WED_DOOR, WED_HOVERING, WED_SEMI_TRANSPARENT, WED_SHADE,
    Are, Tis, Wed, decode_pvrz, render_background, wed_outline,
)
from ie2toee import Placement, _ear_clip, write_clipping

# A leftover ear or a full curtain thinner than this (px^2) is called a sliver.
SLIVER_AREA = 8.0
# Skinny if twice-area / longest-edge (altitude) is below this many pixels.
SLIVER_HEIGHT = 1.25


def old_wed_outline(pts, flags):
    """Pre-fix parser: treated bit 1 (SemiTransparent) as hovering."""
    pts = list(pts)
    base = None
    if flags & WED_SEMI_TRANSPARENT and len(pts) >= 2:
        base, pts = (pts[0], pts[1]), pts[2:]
    elif flags & WED_SHADE and len(pts) >= 2:
        base = (pts[0], pts[1])
    return base, pts


def raw_points(wall):
    """Undo HoveringWall stripping so the original vertex list can be re-parsed."""
    if wall['flags'] & WED_HOVERING and wall['baseline']:
        return list(wall['baseline']) + list(wall['points'])
    return list(wall['points'])


def signed_area(pts):
    if len(pts) < 3:
        return 0.0
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def tri_area(a, b, c):
    return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) * 0.5


def meshed(pts):
    """(triangles, meshed_area, sliver_count, expected_tris)."""
    if len(pts) < 3:
        return [], 0.0, 0, 0
    tris = _ear_clip(pts)
    area = sum(tri_area(pts[a], pts[b], pts[c]) for a, b, c in tris)
    slivers = 0
    for a, b, c in tris:
        ta = tri_area(pts[a], pts[b], pts[c])
        e = max(((pts[a][0] - pts[b][0]) ** 2 + (pts[a][1] - pts[b][1]) ** 2) ** 0.5,
                ((pts[b][0] - pts[c][0]) ** 2 + (pts[b][1] - pts[c][1]) ** 2) ** 0.5,
                ((pts[c][0] - pts[a][0]) ** 2 + (pts[c][1] - pts[a][1]) ** 2) ** 0.5)
        if ta < SLIVER_AREA or (e and 2 * ta / e < SLIVER_HEIGHT):
            slivers += 1
    return tris, area, slivers, max(0, len(pts) - 2)


def edges_intersect(p, q, r, s):
    """Proper intersection of open segments pq and rs (shared endpoints do not count)."""
    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    def mid(a, b, c):
        return (min(a[0], b[0]) < c[0] < max(a[0], b[0]) and min(a[1], b[1]) < c[1] < max(a[1], b[1])
                if (a[0] == b[0] or a[1] == b[1]) and cross(a, b, c) == 0 else
                min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])
                if cross(a, b, c) == 0 else False)
    d1, d2, d3, d4 = cross(p, q, r), cross(p, q, s), cross(r, s, p), cross(r, s, q)
    if (d1 == 0 and mid(p, q, r)) or (d2 == 0 and mid(p, q, s)) or (d3 == 0 and mid(r, s, p)) or (d4 == 0 and mid(r, s, q)):
        # colinear overlap / midpoint on the other segment, excluding endpoints
        for pt, a, b in ((r, p, q), (s, p, q), (p, r, s), (q, r, s)):
            if pt not in (a, b) and mid(a, b, pt):
                return True
        return False
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def self_intersecting(pts):
    n = len(pts)
    if n < 4:
        return False
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 1, n):
            if abs(i - j) % n <= 1 or (i == 0 and j == n - 1) or (j == 0 and i == n - 1):
                continue
            # skip adjacent edges
            if (j + 1) % n == i or (i + 1) % n == j:
                continue
            if edges_intersect(a, b, pts[j], pts[(j + 1) % n]):
                return True
    return False


def point_in_tri(p, a, b, c, eps=0.0):
    """Barycentric inclusion. eps is in barycentric units; leave at 0 (a 0.25
    slop was large enough to pull in points tens of pixels outside a wall)."""
    def cross(u, v):
        return u[0] * v[1] - u[1] * v[0]
    v0, v1, v2 = (c[0] - a[0], c[1] - a[1]), (b[0] - a[0], b[1] - a[1]), (p[0] - a[0], p[1] - a[1])
    den = cross(v0, v1)
    if den == 0:
        return False
    u = cross(v2, v1) / den
    v = cross(v0, v2) / den
    return u >= -eps and v >= -eps and (u + v) <= 1 + eps


def point_in_mesh(p, pts, tris):
    return any(point_in_tri(p, pts[a], pts[b], pts[c]) for a, b, c in tris)


def flag_bits(flags):
    names = []
    if flags & WED_SHADE:
        names.append('shade')
    if flags & WED_SEMI_TRANSPARENT:
        names.append('semi')
    if flags & WED_HOVERING:
        names.append('hover')
    if flags & WED_COVER_ANIMATIONS:
        names.append('cover')
    if flags & WED_DOOR:
        names.append('door')
    unknown = flags & ~(WED_SHADE | WED_SEMI_TRANSPARENT | WED_HOVERING | WED_COVER_ANIMATIONS | WED_DOOR)
    if unknown:
        names.append('unk=0x%02x' % unknown)
    return '+'.join(names) or 'none'


def poly_key(pts):
    return tuple((int(x), int(y)) for x, y in pts)


def _mesh_record(raw, flags):
    old_base, old_pts = old_wed_outline(raw, flags)
    new_base, new_pts = wed_outline(raw, flags)
    old_tris, old_area, old_sliver, old_need = meshed(old_pts)
    new_tris, new_area, new_sliver, new_need = meshed(new_pts)
    return dict(
        flags=flags, flag_names=flag_bits(flags), n_raw=len(raw),
        old_pts=old_pts, new_pts=new_pts, old_base=old_base, new_base=new_base,
        old_tris=old_tris, new_tris=new_tris,
        old_area=old_area, new_area=new_area,
        old_slivers=old_sliver, new_slivers=new_sliver,
        old_need=old_need, new_need=new_need,
        old_zero=len(old_pts) >= 3 and len(old_tris) == 0,
        new_zero=len(new_pts) >= 3 and len(new_tris) == 0,
        old_partial=len(old_pts) >= 3 and 0 < len(old_tris) < old_need,
        new_partial=len(new_pts) >= 3 and 0 < len(new_tris) < new_need,
        old_self_x=self_intersecting(old_pts),
        new_self_x=self_intersecting(new_pts),
        extra_area=max(0.0, old_area - new_area),
        hovering=bool(flags & WED_HOVERING),
        semi=bool(flags & WED_SEMI_TRANSPARENT),
    )



def cluster_points(points, radius=80, pad=32):
    """Greedy clusters of (name,x,y) within radius. Returns list of dicts with a padded box."""
    leftover = list(points)
    clusters = []
    while leftover:
        seed = leftover.pop(0)
        group = [seed]
        changed = True
        while changed:
            changed = False
            keep = []
            for p in leftover:
                if any((p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2 <= radius ** 2 for q in group):
                    group.append(p); changed = True
                else:
                    keep.append(p)
            leftover = keep
        xs, ys = [p[1] for p in group], [p[2] for p in group]
        box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        clusters.append(dict(names=[p[0] for p in group], box=list(box),
                             box_area=(box[2] - box[0] + 1) * (box[3] - box[1] + 1)))
    return clusters

def audit_walls(walls, doors=(), points=()):
    """Audit already-parsed Wed.walls (new outline) plus optional door polys and test points.

    points: iterable of (name, x, y). A point is 'covered' if it falls in a meshed triangle.
    """
    recs = []
    for i, w in enumerate(walls):
        rec = _mesh_record(raw_points(w), w['flags'])
        rec['index'] = i
        rec['kind'] = 'wall'
        recs.append(rec)

    door_in_walls = 0
    wall_keys = {poly_key(raw_points(w)) for w in walls if w['points'] or w['baseline']}
    door_poly_count = 0
    for d in doors:
        for state, polys in (('open', d.get('open_polys') or ()), ('closed', d.get('closed_polys') or ())):
            for p in polys:
                door_poly_count += 1
                if poly_key(raw_points(p)) in wall_keys:
                    door_in_walls += 1

    covered_old, covered_new = [], []
    for name, x, y in points:
        in_old = [r['index'] for r in recs if point_in_mesh((x, y), r['old_pts'], r['old_tris'])]
        in_new = [r['index'] for r in recs if point_in_mesh((x, y), r['new_pts'], r['new_tris'])]
        if in_old:
            covered_old.append(dict(name=name, x=x, y=y, walls=in_old))
        if in_new:
            covered_new.append(dict(name=name, x=x, y=y, walls=in_new))

    def count(pred):
        return sum(1 for r in recs if pred(r))

    hover = [r for r in recs if r['hovering']]
    summary = dict(
        walls=len(recs),
        empty=sum(1 for r in recs if r['n_raw'] < 3),
        hovering=len(hover),
        semi=count(lambda r: r['semi']),
        flag_counts=dict(Counter(r['flags'] for r in recs)),
        unknown_flag_bits=sorted({r['flags'] & ~(WED_SHADE | WED_SEMI_TRANSPARENT | WED_HOVERING | WED_COVER_ANIMATIONS | WED_DOOR)
                                  for r in recs} - {0}),
        doors=len(doors),
        door_polys=door_poly_count,
        door_polys_also_in_walls=door_in_walls,
        old=dict(
            tris=sum(len(r['old_tris']) for r in recs),
            meshed_area=round(sum(r['old_area'] for r in recs), 1),
            zero=count(lambda r: r['old_zero']),
            partial=count(lambda r: r['old_partial']),
            slivers=sum(r['old_slivers'] for r in recs),
            self_x=count(lambda r: r['old_self_x']),
        ),
        new=dict(
            tris=sum(len(r['new_tris']) for r in recs),
            meshed_area=round(sum(r['new_area'] for r in recs), 1),
            zero=count(lambda r: r['new_zero']),
            partial=count(lambda r: r['new_partial']),
            slivers=sum(r['new_slivers'] for r in recs),
            self_x=count(lambda r: r['new_self_x']),
        ),
        extra_meshed_area=round(sum(r['extra_area'] for r in recs), 1),
        hover_extra_meshed_area=round(sum(r['extra_area'] for r in hover), 1),
        points_covered_old=covered_old,
        points_covered_new=covered_new,
    )
    return recs, summary


def warn_converted_walls(walls, area_name, file=None):
    """Called from convert(): print leftover triangulation problems after the flag fix."""
    file = sys.stderr if file is None else file
    recs, s = audit_walls(walls)
    problems = []
    if s['new']['zero']:
        problems.append('%d outline(s) with 0 triangles' % s['new']['zero'])
    if s['new']['partial']:
        problems.append('%d partial ear-clip(s)' % s['new']['partial'])
    deg = sum(1 for r in recs for a, b, c in r['new_tris']
              if tri_area(r['new_pts'][a], r['new_pts'][b], r['new_pts'][c]) <= 1e-6)
    if deg:
        problems.append('%d degenerate (zero-area) triangle(s)' % deg)
    if problems:
        print('warning: %s clipping: %s' % (area_name, '; '.join(problems)), file=file)
    return s


def load_points(g, are, area):
    """Actor feet in IE pixels. Kegs (IWD2 10keg*) are tagged so the AR1001 check can find them."""
    pts = []
    for actor in getattr(are, 'actors', ()) or ():
        name = (actor.get('name') or actor.get('cre') or '?')
        cre = (actor.get('cre') or '').lower()
        label = name
        if cre.startswith('10keg') or 'keg' in (name or '').lower():
            label = 'KEG:%s' % (name or cre)
        pts.append((label, int(actor['x']), int(actor['y'])))
    return pts


def audit_game(game_dir, prefix='', out=None, write_clipping_meshes=False, overlay_areas=(), keg_area='AR1001'):
    g = iefs.IEGame(game_dir)
    areas = []
    for res in g.list('are'):
        try:
            are = Are(g.read(res, 'are'))
        except Exception as e:
            areas.append(dict(area=res.upper(), error='are: %s' % e))
            continue
        wed_name = are.wed or res
        if not g.exists(wed_name, 'wed'):
            areas.append(dict(area=res.upper(), error='missing wed %s' % wed_name))
            continue
        wed = Wed(g.read(wed_name, 'wed'))
        points = load_points(g, are, res)
        recs, summary = audit_walls(wed.walls, wed.doors, points)
        summary['area'] = res.upper()
        summary['wed'] = wed_name.upper()
        summary['size_px'] = list(wed.size_px)
        # Raster union of meshed triangles: accurate over-occlusion pixel count (no TIS needed).
        W, H = wed.size_px
        old_px, new_px = raster_coverage(W, H, recs)
        summary['old']['raster_px'] = int(old_px)
        summary['new']['raster_px'] = int(new_px)
        summary['extra_raster_px'] = int(max(0, old_px - new_px))
        # Keg / named-point coverage already in summary; add a compact keg view for keg_area
        if res.upper() == keg_area.upper() or any(n.startswith('KEG:') for n, _, _ in points):
            kegs = [(n, x, y) for n, x, y in points if n.startswith('KEG:')]
            keg_box = None
            keg_px = dict(old=0, new=0, box=None, box_area=0)
            if kegs:
                xs, ys = [x for _, x, _ in kegs], [y for _, _, y in kegs]
                keg_box = (max(0, min(xs) - 48), max(0, min(ys) - 48),
                           min(W - 1, max(xs) + 48), min(H - 1, max(ys) + 48))
                keg_px = dict(
                    old=raster_region(recs, keg_box, 'old'),
                    new=raster_region(recs, keg_box, 'new'),
                    box=list(keg_box),
                    box_area=(keg_box[2] - keg_box[0] + 1) * (keg_box[3] - keg_box[1] + 1),
                )
            clusters = cluster_points(kegs)
            for c in clusters:
                c['old'] = raster_region(recs, c['box'], 'old')
                c['new'] = raster_region(recs, c['box'], 'new')
            summary['kegs'] = dict(
                count=len(kegs),
                covered_old=[c for c in summary['points_covered_old'] if c['name'].startswith('KEG:')],
                covered_new=[c for c in summary['points_covered_new'] if c['name'].startswith('KEG:')],
                region=keg_px,
                clusters=clusters,
            )
        if write_clipping_meshes and out:
            name = prefix + res.upper()
            mapdir = os.path.join(out, 'maps', name)
            clipdir = os.path.join(out, 'art', 'clip', name)
            os.makedirs(mapdir, exist_ok=True)
            pl = Placement(*wed.size_px)
            nclip, ntri = write_clipping(wed.walls, pl, wed.size_px[1], mapdir, clipdir, name)
            summary['written'] = dict(meshes=nclip, triangles=ntri, name=name)
        # drop bulky per-wall geometry from the JSON summary; keep indexes of interesting walls
        interesting = [r['index'] for r in recs
                       if r['extra_area'] > 50 or r['old_zero'] or r['old_partial']
                       or r['new_zero'] or r['new_partial'] or r['new_slivers'] or r['old_self_x'] or r['new_self_x']]
        summary['interesting_walls'] = interesting
        summary['hover_extra_top'] = sorted(
            ({'index': r['index'], 'extra_area': round(r['extra_area'], 1),
              'old_area': round(r['old_area'], 1), 'new_area': round(r['new_area'], 1),
              'old_tris': len(r['old_tris']), 'new_tris': len(r['new_tris']),
              'flags': r['flags']} for r in recs if r['extra_area'] > 1),
            key=lambda d: -d['extra_area'])[:8]
        areas.append(summary)
        if overlay_areas and res.upper() in overlay_areas:
            summary['_recs'] = recs  # for the painter
            summary['_wed'] = wed
            summary['_g'] = g
            summary['_points'] = points
    return areas


def raster_coverage(W, H, recs, scale=1):
    """Return (old_pixel_count, new_pixel_count) for filled ear-clip triangles."""
    # Downsample very large maps so a full-game audit stays cheap.
    if W * H > 4_000_000:
        scale = 0.5
    w, h = max(1, int(W * scale)), max(1, int(H * scale))

    def paint(key_pts, key_tris):
        im = Image.new('L', (w, h), 0)
        d = ImageDraw.Draw(im)
        for r in recs:
            pts = r[key_pts]
            tris = r[key_tris]
            if not tris:
                continue
            for a, b, c in tris:
                poly = [(pts[i][0] * scale, pts[i][1] * scale) for i in (a, b, c)]
                d.polygon(poly, fill=255)
        return int(np.asarray(im).astype(bool).sum())

    return paint('old_pts', 'old_tris'), paint('new_pts', 'new_tris')


def raster_region(recs, box, which):
    """Covered pixel count inside inclusive box (x0,y0,x1,y1) for 'old' or 'new' meshes."""
    x0, y0, x1, y1 = [int(v) for v in box]
    if x1 < x0 or y1 < y0:
        return 0
    w, h = x1 - x0 + 1, y1 - y0 + 1
    im = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(im)
    pts_k, tris_k = ('old_pts', 'old_tris') if which == 'old' else ('new_pts', 'new_tris')
    for r in recs:
        for a, b, c in r[tris_k]:
            poly = [(r[pts_k][i][0] - x0, r[pts_k][i][1] - y0) for i in (a, b, c)]
            d.polygon(poly, fill=255)
    return int(np.asarray(im).astype(bool).sum())


def _font(size):
    try:
        return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', size)
    except OSError:
        return ImageFont.load_default()


def render_overlay(g, wed, recs, points, title, dest, keg_boxes=()):
    """Background + after-fix outlines, with the pre-fix over-occlusion filled in red."""
    tis_name = wed.overlays[0]['tis']
    W, H = wed.size_px
    def tis_for(name):
        night = name.upper().endswith('N') and len(name) > 6
        loader = lambda page, name=name, night=night: decode_pvrz(
            g.read(f'{name[0]}{name[2:6]}{"N" if night else ""}{page:02d}', 'pvrz'))
        return Tis(g.read(name, 'tis'), loader)
    try:
        bg = render_background(wed, tis_for(tis_name))
    except Exception as e:
        print('warning: background for %s failed (%s); drawing on a blank canvas' % (title, e), file=sys.stderr)
        bg = np.zeros((H, W, 4), np.uint8)
        bg[..., 3] = 255
    rgb = Image.fromarray(bg[..., :3]).convert('RGB')
    rgb = ImageEnhance.Brightness(rgb).enhance(0.55)
    draw = ImageDraw.Draw(rgb, 'RGBA')
    # Pre-fix meshed triangles (over-occlusion) in red; after-fix outlines in lime/cyan
    for r in recs:
        if r['old_tris'] and r['extra_area'] > 1:
            for a, b, c in r['old_tris']:
                draw.polygon([r['old_pts'][a], r['old_pts'][b], r['old_pts'][c]], fill=(255, 40, 40, 70))
        if r['new_pts'] and len(r['new_pts']) >= 2:
            col = (80, 255, 80, 230) if r['hovering'] else (0, 210, 255, 220)
            xy = [(int(x), int(y)) for x, y in r['new_pts']]
            draw.line(xy + [xy[0]], fill=col, width=2)
        if r['new_base']:
            (x0, y0), (x1, y1) = r['new_base']
            draw.line([(x0, y0), (x1, y1)], fill=(255, 180, 0, 255), width=2)
    font, font_s = _font(14), _font(11)
    for name, x, y in points:
        keg = name.startswith('KEG:')
        r = 8 if keg else 4
        draw.ellipse((x - r, y - r, x + r, y + r), outline=(255, 255, 255, 255), width=2)
        if keg:
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(255, 220, 60, 255))
            label = name.split(':', 1)[-1]
            draw.text((x + 10, y - 16), label, font=font_s, fill=(255, 255, 255, 255))
    for box in keg_boxes:
        x0, y0, x1, y1 = box
        draw.rectangle((x0, y0, x1, y1), outline=(255, 255, 0, 255), width=2)
    # caption bar
    bar = Image.new('RGB', (rgb.width, 48), (18, 18, 22))
    d = ImageDraw.Draw(bar)
    d.text((10, 6), title, font=_font(16), fill=(255, 255, 255))
    d.text((10, 26), 'Red fill: pre-fix meshed area (over-occlusion). Lime: hovering caps after the fix. Cyan: shade walls. Gold: baselines.',
           font=font_s, fill=(200, 200, 200))
    sheet = Image.new('RGB', (rgb.width, rgb.height + 48), (18, 18, 22))
    sheet.paste(bar, (0, 0))
    sheet.paste(rgb, (0, 48))
    os.makedirs(os.path.dirname(dest) or '.', exist_ok=True)
    sheet.save(dest)
    return dest


def summarise(areas, game_label):
    ok = [a for a in areas if 'error' not in a]
    err = [a for a in areas if 'error' in a]
    def tot(path):
        keys = path.split('.')
        s = 0
        for a in ok:
            v = a
            for k in keys:
                v = v[k]
            s += v
        return s
    affected = [a for a in ok if a['extra_meshed_area'] > 1 or a['old']['zero'] or a['old']['partial']]
    still_broken = [a for a in ok if a['new']['zero'] or a['new']['partial'] or a['new']['slivers']]
    keg_areas = [a for a in ok if a.get('kegs')]
    out = dict(
        game=game_label,
        areas=len(ok),
        errors=[{'area': a['area'], 'error': a['error']} for a in err],
        areas_affected=len(affected),
        areas_still_broken=len(still_broken),
        walls=tot('walls'),
        hovering=tot('hovering'),
        semi=tot('semi'),
        doors=tot('doors'),
        door_polys=tot('door_polys'),
        door_polys_also_in_walls=tot('door_polys_also_in_walls'),
        unknown_flag_bits=sorted({b for a in ok for b in a['unknown_flag_bits']}),
        before=dict(
            tris=tot('old.tris'),
            meshed_area=round(tot('old.meshed_area'), 1),
            raster_px=tot('old.raster_px'),
            zero=tot('old.zero'),
            partial=tot('old.partial'),
            slivers=tot('old.slivers'),
            self_x=tot('old.self_x'),
        ),
        after=dict(
            tris=tot('new.tris'),
            meshed_area=round(tot('new.meshed_area'), 1),
            raster_px=tot('new.raster_px'),
            zero=tot('new.zero'),
            partial=tot('new.partial'),
            slivers=tot('new.slivers'),
            self_x=tot('new.self_x'),
        ),
        extra_meshed_area=round(tot('extra_meshed_area'), 1),
        extra_raster_px=tot('extra_raster_px'),
        hover_extra_meshed_area=round(tot('hover_extra_meshed_area'), 1),
        top_overocclusion=sorted(
            ({'area': a['area'], 'extra_meshed_area': a['extra_meshed_area'],
              'extra_raster_px': a['extra_raster_px'],
              'old_area': a['old']['meshed_area'], 'new_area': a['new']['meshed_area'],
              'old_zero': a['old']['zero'], 'new_zero': a['new']['zero']} for a in ok),
            key=lambda d: -d['extra_meshed_area'])[:12],
        still_broken_areas=[{'area': a['area'], 'zero': a['new']['zero'],
                             'partial': a['new']['partial'], 'slivers': a['new']['slivers'],
                             'self_x': a['new']['self_x']} for a in still_broken],
        kegs=[{'area': a['area'], **a['kegs']} for a in keg_areas],
    )
    return out, affected, still_broken


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--game', required=True, help='IE install (folder with chitin.key)')
    ap.add_argument('--label', help='label in the summary (default: basename of --game)')
    ap.add_argument('--prefix', default='', help='ToEE map folder prefix (I2 for IWD2)')
    ap.add_argument('--out', help='write summary JSON, optional clipping meshes, and overlays here')
    ap.add_argument('--write-clipping', action='store_true', help='rewrite clipping.cgf/.cif and .dag under --out')
    ap.add_argument('--overlays', default='', help='comma-separated area resrefs to paint, or "auto" for the worst cases')
    ap.add_argument('--overlay-count', type=int, default=4, help='how many auto overlays to paint (plus AR1001 if present)')
    ap.add_argument('--keg-area', default='AR1001')
    a = args = ap.parse_args()
    if a.write_clipping and not a.out:
        ap.error('--write-clipping needs --out')
    label = a.label or os.path.basename(os.path.abspath(a.game))
    overlay_set = set()
    auto = False
    if a.overlays.strip().lower() == 'auto':
        auto = True
    elif a.overlays.strip():
        overlay_set = {x.strip().upper() for x in a.overlays.split(',') if x.strip()}
    # First pass may need recs for auto-chosen overlays: audit all, then paint.
    want = set(overlay_set)
    if auto:
        want.add(a.keg_area.upper())
    areas = audit_game(a.game, prefix=a.prefix, out=a.out, write_clipping_meshes=a.write_clipping,
                       overlay_areas=want, keg_area=a.keg_area)
    summary, affected, still = summarise(areas, label)
    # Auto-pick worst over-occlusion areas (and always include keg_area if it exists)
    paint = set(overlay_set)
    if auto:
        paint = {d['area'] for d in summary['top_overocclusion'][:a.overlay_count]}
        if any(x['area'] == a.keg_area.upper() for x in areas if 'error' not in x):
            paint.add(a.keg_area.upper())
        # re-audit just those with recs retained — first pass may not have kept recs for all
        missing = [ar for ar in paint if not any(x.get('area') == ar and x.get('_recs') for x in areas)]
        if missing:
            more = audit_game(a.game, overlay_areas=set(missing), keg_area=a.keg_area)
            by = {x['area']: x for x in more if '_recs' in x}
            for row in areas:
                if row.get('area') in by:
                    row['_recs'] = by[row['area']]['_recs']
                    row['_wed'] = by[row['area']]['_wed']
                    row['_g'] = by[row['area']]['_g']
                    row['_points'] = by[row['area']]['_points']
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        slim = []
        for row in areas:
            slim.append({k: v for k, v in row.items() if not k.startswith('_')})
        path = os.path.join(a.out, '%s-audit.json' % label.replace(' ', '_'))
        json.dump(dict(summary=summary, areas=slim), open(path, 'w'), indent=1)
        print('wrote', path)
        if paint:
            ovdir = os.path.join(a.out, 'overlays')
            os.makedirs(ovdir, exist_ok=True)
            for row in areas:
                if row.get('area') not in paint or '_recs' not in row:
                    continue
                kegs = [(n, x, y) for n, x, y in row['_points'] if n.startswith('KEG:')]
                boxes = []
                if kegs:
                    # one box around all kegs, padded
                    xs, ys = [x for _, x, _ in kegs], [y for _, _, y in kegs]
                    boxes.append((min(xs) - 40, min(ys) - 40, max(xs) + 40, max(ys) + 40))
                dest = os.path.join(ovdir, '%s-%s.png' % (label.replace(' ', '_'), row['area']))
                title = '%s %s  over-occlusion area %.0f px^2  raster %d -> %d' % (
                    label, row['area'], row['extra_meshed_area'],
                    row['old']['raster_px'], row['new']['raster_px'])
                render_overlay(row['_g'], row['_wed'], row['_recs'], row['_points'], title, dest, boxes)
                print('overlay', dest)
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()

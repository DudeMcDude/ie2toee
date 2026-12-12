#!/usr/bin/env python3
"""Prototype: convert one IE area (BG/IWD/IWD2) into a ToEE/Temple+ map folder.

  python3 ie2toee.py --game <IE install> --area AR1000 --out <outdir> [--map-id 5012] [--ground-id 900]
                     [--guidance guidance/iwd.json] [--closed-doors] [--preview] [--overrides overrides/iwd]

Writes (all derived from the player's own files, on the player's machine):
  art/ground/<AREA>/yyyyxxxx.jpg  256x256 background tiles (+ <AREA>_night if an N variant exists)
  maps/<AREA>/*.sec               per-subtile Block/FlyOver bits + footstep material from the SR map
  maps/<AREA>/map.prp, mapinfo.txt, global.lit, fog.col, gmesh.gmf/gmi (empty), pathnode.pnd
  maps/<AREA>/clipping.cgf/.cif + art/clip/<AREA>/*.dag   occluders built from WED wall polygons
  <AREA>_snippets.txt  lines for art/ground/ground.mes, rules/MapList.mes, mes/map_names.mes
  <AREA>_objects.json  entrances/actors/doors/containers/regions/animations in ToEE tile coords
  <AREA>_doors.json, ie_doors_<area>.py   per door: default state, portal position, open/closed Block masks per tile
  art/ground/<AREA>_doors/*.tga  open/closed WED tile variants of every door (ground patches for runtime/ie_doors.py)
  <AREA>_preview.png   (optional) background with walkability overlay
"""
import argparse, json, math, os, struct, sys
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from iefs import IEGame
from ieformats import Tis, Wed, Are, render_background, load_index_bmp, decode_pvrz, door_cell_tiles

INCH_PER_TILE = 28.284271247461900976  # infrastructure/location.h
GROUND_TILE = 256                       # TerrainSystem::TileSize
GROUND_W, GROUND_H = 66 * 256, 71 * 256 # TerrainSystem::MapWidthTiles/HeightTiles
MAP_LIMIT = 960
SECTOR = 64
COS_ELEV = math.cos(0.77539754)         # gfx::WorldCamera pitch: screen px per inch of height
# Ground-canvas pixel of the top vertex of tile (u,v): ((v-u)*20 + CAL_X, (u+v)*14 + CAL_Y).
# Derived from TerrainSystem::Render + LocationSys::ToTranslation (map centre tile 480,480);
# CAL_DX/CAL_DY are empirical corrections from calibration (see calibrate.py / plan.md).
CAL_X0 = 8448 - 40 + 20
CAL_Y0 = 9088 - 14 - 960 * 14
CAL_DX, CAL_DY = 0.0, 0.0
SR_CELL_W, SR_CELL_H = 16, 12

BLOCK0, FLY0 = 0x200, 0x40000
DOOR_BLOCK_VALUE = 0   # search-map value used for impeded door cells (block)
MATERIAL = dict(ReservedBlocked=0, ReservedFlyOver=1, Dirt=2, Grass=3, Water=4, DeepWater=5,
                Ice=6, Fire=7, Wood=8, Stone=9, Metal=10, Marsh=11)

DEFAULT_GUIDANCE = {
    # IWD/IWD2 terrain.2da PASSABLE row (gemRB unhardcoded/iwd*): 1 walk, 2 travel, 4 opaque, 8 sidewall
    "searchmap": {
        "0": ["block", "ReservedBlocked"], "1": ["walk", "Dirt"], "2": ["walk", "Wood"],
        "3": ["walk", "Wood"], "4": ["walk", "Stone"], "5": ["walk", "Grass"], "6": ["walk", "Water"],
        "7": ["walk", "Stone"], "8": ["flyover", "ReservedFlyOver"], "9": ["walk", "Wood"],
        "10": ["block", "ReservedBlocked"], "11": ["walk", "Ice"], "12": ["flyover", "DeepWater"],
        "13": ["block", "ReservedBlocked"], "14": ["walk", "Dirt"], "15": ["walk", "Grass"]},
    "scale": 1.0,
    "jpeg_quality": 92,
    "pathnode_spacing_tiles": 10,
    "pathnode_link_tiles": 28,
    # outdoor areas: walkable corridors narrower than 2*cells+1 search-map cells (docks, bridges, shore paths that
    # IE's small actors walk but a ToEE party leader cannot) grow by `cells` into adjacent flyover (water) cells.
    # Per-area: "areas": {"AR1000": {"widen_narrow": 0}} disables it; "searchmap_fix" rects still apply after it;
    # "anchor_fix": {"To1201": [u, v]} overrides a travel region's anchor (its exit icon / trigger point).
    "widen_narrow": 0,   # opt-in (e.g. 2); off by default
    # lenient blocker edges (lenient_edges): subtiles shaved off the edges of thick blocked regions, since a ToEE
    # mover's radius reaches well past its model; walls keep a core, thin walls and door cells are not touched.
    # Per-area "edge_leniency" overrides it. Off by default (IWD's maps and hand overrides were tuned without it).
    "edge_leniency": 0,
    "placement": "centre",   # or [cx, cy] canvas offset of the IE image's top-left pixel
    "cal": [0.0, 0.0],       # extra canvas-pixel correction (CAL_DX, CAL_DY)
    "areas": {
        # walkable apron on the stone threshold in front of the exit door (SR cells x 13-15, y 28-31; the art shows
        # floor there): the exit icon at the door was on a 1-2 tile sliver the party could not path onto
        # Easthaven dock (Jhonen's route, path nodes 107-118): the IE search map pinches the plank walkway and its link
        # to the snow bank to 1-2 cells; 14 cells (snow / planks in the art) at the pinch let the leader-radius bake through
        "AR1000": {"searchmap_fix": [[115,95,2,3,11],[114,97,1,1,11],[114,98,1,5,2],[115,102,1,2,2],[115,103,1,1,2],[116,104,1,2,2],[117,106,1,1,2],[118,107,1,1,2],[119,108,1,1,2],[120,109,1,1,2],[56,201,1,1,2],[57,202,1,1,2],[50,198,1,1,2],[49,197,1,1,2]]},
        "AR1009": {"searchmap_fix": [[13, 28, 3, 4, 9]]},
        # AR1200 To1201 cave mouth: the icon (481,459) ended a 1-tile corridor (u=481, v=459-462) a radius-25 PC could not
        # fit; 4 cells make tiles (480,461) and (482,460-462) walkable so the corridor is 3 tiles wide, and 5 more (the
        # rows above/beside the icon tile, the cave mouth's tip) give the icon tile itself room for the PC radius
        # AR1200 To1201 cave mouth: the icon sat at the end of a 1-tile corridor; a 9-cell shave there (2026-10-28) did not
        # give the PC radius a connected route (offline fit check 2026-10-30), so it was removed: the icon + anchor sit at
        # (481,463), just outside the cave mouth, where the leader stops (approved by Shai, 2026-10-28)
        "AR1200": {"anchor_fix": {"To1201": [481, 463]}},
        # AR1201: the IE container point is the chest's launch point, ~1.5 tiles from the chest drawn in the art; the ToEE
        # chest objects go to the tile of their IE polygon's centre instead
        "AR1201": {"container_fix": {"Chest 1": [489, 433], "Chest 2": [504, 500]}},
    }
}


class Placement:
    """IE pixel <-> ToEE ground-canvas pixel <-> continuous ToEE tile coords."""

    def __init__(self, w, h, scale=1.0, offset=None, cal=(CAL_DX, CAL_DY)):
        self.scale = scale
        self.w, self.h = int(round(w * scale)), int(round(h * scale))
        if self.w > GROUND_W or self.h > GROUND_H:
            raise ValueError(f'area {self.w}x{self.h}px exceeds ToEE ground canvas {GROUND_W}x{GROUND_H}')
        if offset is None or offset == 'centre':
            self.cx, self.cy = (GROUND_W - self.w) // 2, (GROUND_H - self.h) // 2
        else:
            self.cx, self.cy = offset
        self.calx, self.caly = CAL_X0 + cal[0], CAL_Y0 + cal[1]

    def ie_to_canvas(self, x, y):
        return self.cx + np.asarray(x, float) * self.scale, self.cy + np.asarray(y, float) * self.scale

    def canvas_to_tile(self, X, Y):
        a = (np.asarray(X) - self.calx) / 20.0   # v - u
        b = (np.asarray(Y) - self.caly) / 14.0   # u + v
        return (b - a) / 2.0, (b + a) / 2.0

    def tile_to_canvas(self, u, v):
        u = np.asarray(u, float); v = np.asarray(v, float)
        return (v - u) * 20.0 + self.calx, (u + v) * 14.0 + self.caly

    def ie_to_tile(self, x, y):
        return self.canvas_to_tile(*self.ie_to_canvas(x, y))

    def tile_to_ie(self, u, v):
        X, Y = self.tile_to_canvas(u, v)
        return (X - self.cx) / self.scale, (Y - self.cy) / self.scale

    def tile_bbox(self):
        xs = np.array([0, self.w, 0, self.w]) / self.scale
        ys = np.array([0, 0, self.h, self.h]) / self.scale
        us, vs = self.ie_to_tile(xs, ys)
        return (int(math.floor(us.min())), int(math.ceil(us.max())), int(math.floor(vs.min())), int(math.ceil(vs.max())))


def write_ground(img, pl, outdir, quality):
    os.makedirs(outdir, exist_ok=True)
    if pl.scale != 1.0:
        img = np.asarray(Image.fromarray(img).resize((pl.w, pl.h), Image.LANCZOS))
    rgb = img[..., :3]
    n = 0
    for ty in range(pl.cy // GROUND_TILE, (pl.cy + pl.h - 1) // GROUND_TILE + 1):
        for tx in range(pl.cx // GROUND_TILE, (pl.cx + pl.w - 1) // GROUND_TILE + 1):
            tile = np.zeros((GROUND_TILE, GROUND_TILE, 3), np.uint8)
            x0, y0 = tx * GROUND_TILE - pl.cx, ty * GROUND_TILE - pl.cy
            sx0, sy0 = max(0, x0), max(0, y0)
            sx1, sy1 = min(pl.w, x0 + GROUND_TILE), min(pl.h, y0 + GROUND_TILE)
            tile[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = rgb[sy0:sy1, sx0:sx1]
            Image.fromarray(tile).save(os.path.join(outdir, f'{ty:04x}{tx:04x}.jpg'), quality=quality)
            n += 1
    return n


def write_townmap(img, pl, outdir, quality):
    """Town map (M key) for the area, from its own background: townmap/<map id>/ in the module. Engine layout (temple.dll
    townmap UI; OpenTemple TownMapData): z4<row><col>.jpg 256px tiles of 1024 townmap units (17x18 grid), z8<row><col>.jpg
    of 2048 units (9x9), map.dat = int32 x, y, w, h of the shown world rect. Townmap units are ground-canvas pixels,
    u = X + 20, v = Y - 1634 (fitted on vanilla Hommlet 5001's tiles vs its ground art, r = 0.998). Tiles outside the
    area are left out, like vanilla's (missing ones only log 'Cannot register texture')."""
    os.makedirs(outdir, exist_ok=True)
    if pl.scale != 1.0:
        img = np.asarray(Image.fromarray(img).resize((pl.w, pl.h), Image.LANCZOS))
    rgb = Image.fromarray(np.ascontiguousarray(img[..., :3]))
    u0, v0 = int(pl.cx - (pl.calx - CAL_X0) + 20), int(pl.cy - (pl.caly - CAL_Y0) - 1634)
    u1, v1 = u0 + pl.w, v0 + pl.h
    if u0 < 0 or v0 < 0 or u1 > 17 * 1024 or v1 > 18 * 1024:
        print(f'warning: area outside the town map grid ({u0},{v0})-({u1},{v1}); no town map written')
        return 0
    n = 0
    for z, cols, rows in ((4, 17, 18), (8, 9, 9)):
        span = 256 * z
        for ty in range(v0 // span, (v1 - 1) // span + 1):
            for tx in range(u0 // span, (u1 - 1) // span + 1):
                if tx >= cols or ty >= rows:
                    continue
                tile = Image.new('RGB', (span, span))
                tile.paste(rgb, (u0 - tx * span, v0 - ty * span))
                tile.resize((256, 256), Image.BOX).save(os.path.join(outdir, f'z{z}{ty:03d}{tx:03d}.jpg'), quality=quality)
                n += 1
    a0, b0 = u0 // 1024 * 1024, v0 // 1024 * 1024    # tile-aligned, like vanilla's map.dat
    a1, b1 = -(-u1 // 1024) * 1024, -(-v1 // 1024) * 1024
    with open(os.path.join(outdir, 'map.dat'), 'wb') as f:
        f.write(struct.pack('<4i', a0 - 8448, b0 + 6000, a1 - a0, b1 - b0))
    return n


def sample_kinds(sr, pl, guidance, SU, SV):
    """kind (0 walk,1 block,2 flyover) and material for continuous tile points."""
    X, Y = pl.tile_to_ie(SU, SV)
    cx = np.floor(X / SR_CELL_W).astype(int)
    cy = np.floor(Y / SR_CELL_H).astype(int)
    inside = (X >= 0) & (Y >= 0) & (cx < sr.shape[1]) & (cy < sr.shape[0])
    val = np.where(inside, sr[np.clip(cy, 0, sr.shape[0] - 1), np.clip(cx, 0, sr.shape[1] - 1)], 255)
    kind = np.full(val.shape, 1, np.int8)
    mat = np.full(val.shape, MATERIAL['ReservedBlocked'], np.int16)
    for k, (what, m) in guidance['searchmap'].items():
        sel = val == int(k)
        kind[sel] = {'walk': 0, 'block': 1, 'flyover': 2}[what]
        mat[sel] = MATERIAL[m]
    return kind, mat


def lenient_edges(kind, keep, n):
    """ToEE movers have a radius (a PC 25 inches, ~2.7 subtiles) that reaches well past the model, while IE search maps
    are drawn for small IE actors: passages, doorways and exit spots that IE walks through are too tight for ToEE.
    So the blocked edges are lenient: `n` times, a blocked subtile next to a walkable one becomes walkable, but only
    where the blocked region is at least 3 subtiles thick there (it lies in a 3x3 block of blocked subtiles), so every
    wall keeps a solid core of at least 1 subtile (thin walls, fences and door leaves stay as they are) and the party
    still cannot walk through buildings. Flyover counts as a blocker too (IWD2 draws most walls and the void around
    interiors as flyover; at water it widens piers and gangways). `keep` cells (door cells, outside the IE image) are
    never shaved. kind: [tu, tv, i, j] (0 walk, 1 block, 2 flyover); returns a new array."""
    S = kind.transpose(0, 2, 1, 3).reshape(kind.shape[0] * 3, kind.shape[1] * 3).copy()
    K = keep.transpose(0, 2, 1, 3).reshape(S.shape)
    H, W = S.shape
    for _ in range(n):
        B = S != 0                   # block and flyover (IWD2 marks most walls/void as flyover, value 8)
        Bp = np.pad(B, 1, constant_values=True)
        core = np.ones_like(B)       # erosion by 3x3
        for dy in range(3):
            for dx in range(3):
                core &= Bp[dy:dy + H, dx:dx + W]
        cp = np.pad(core, 1, constant_values=False)
        thick = np.zeros_like(B)     # opening: dilation of the core by 3x3
        for dy in range(3):
            for dx in range(3):
                thick |= cp[dy:dy + H, dx:dx + W]
        Wp = np.pad(S == 0, 1, constant_values=False)
        edge = np.zeros_like(B)
        for dy in range(3):
            for dx in range(3):
                edge |= Wp[dy:dy + H, dx:dx + W]
        thin = B & ~thick            # thin walls / fences: never shaved, and neither are the cells that join them to a
        # thick wall (else the joint would open a gap beside them). Lone 1-2 subtile nubs (the stair steps a diagonal
        # IE cell edge leaves) are not walls: they are shaved like the edge they stick out of
        tp2 = np.pad(thin, 2, constant_values=False)
        n5 = np.zeros(B.shape, np.int16)
        for dy in range(5):
            for dx in range(5):
                n5 += tp2[dy:dy + H, dx:dx + W]
        nub = thin & (n5 <= 2) & edge
        thin &= ~nub
        tp = np.pad(thin, 1, constant_values=False)
        near_thin = np.zeros_like(B)
        for dy in range(3):
            for dx in range(3):
                near_thin |= tp[dy:dy + H, dx:dx + W]
        free = ((B & thick & ~core & edge) | nub) & ~K & ~near_thin
        if not free.any():
            break
        S[free] = 0
    return S.reshape(kind.shape[0], 3, kind.shape[1], 3).transpose(0, 2, 1, 3).copy()



def build_tile_grid(sr, pl, guidance, bbox, protect=None, lenient=0):
    """Per tile in bbox: flags (Block/FlyOver per subtile, sampled at the 3x3 subtile centres) and
    footstep material. Outside the IE image = blocked.
    lenient > 0: lenient_edges() shaves that many subtiles off the edges of thick blocked regions (`protect`: an
    SR-shaped bool mask of cells never shaved, the door cells)."""
    u0, u1, v0, v1 = bbox
    U, V = np.meshgrid(np.arange(u0, u1), np.arange(v0, v1), indexing='ij')
    sub = (np.arange(3) + 0.5) / 3.0
    SU = U[..., None, None] + sub[None, None, :, None]   # [..., i(x), j(y)]
    SV = V[..., None, None] + sub[None, None, None, :]
    kind, mat = sample_kinds(sr, pl, guidance, SU, SV)
    if lenient:
        keep = sample_kinds(np.where(protect, 0, 1).astype(sr.dtype) if protect is not None else np.ones_like(sr),
                            pl, {'searchmap': {'0': ['block', 'ReservedBlocked'], '1': ['walk', 'Dirt']}}, SU, SV)[0] != 0
        k0 = kind
        kind = lenient_edges(kind, keep, lenient)   # (outside the image samples as blocked in `keep` too: never shaved)
        mat = mat.copy(); mat[(kind == 0) & (k0 != 0)] = -1   # shaved: footstep material from the tile's other subtiles
    shift = (np.arange(3)[:, None] + 3 * np.arange(3)[None, :])   # i + 3j  (BlockX{i}Y{j})
    flags = ((kind == 1) * (BLOCK0 << shift)).sum((-1, -2)) | ((kind == 2) * (FLY0 << shift)).sum((-1, -2))
    walk = (kind == 0).reshape(*kind.shape[:2], 9)
    fm = mat.reshape(*mat.shape[:2], 9)
    tmat = fm[..., 4].copy()
    for a, b in zip(*np.nonzero(walk.any(-1))):
        vals, cnt = np.unique(fm[a, b][walk[a, b] & (fm[a, b] >= 0)], return_counts=True)
        tmat[a, b] = vals[cnt.argmax()] if len(vals) else MATERIAL['Dirt']
    return U, V, flags.astype(np.uint32), tmat.astype(np.uint8), kind


def sector_bytes(tiles_flags, tiles_mat):
    """Minimal vanilla-compatible .sec (layout checked against vanilla sectors / OpenTemple)."""
    out = bytearray(struct.pack('<i', 0))
    t = np.zeros((4096, 16), np.uint8)
    t[:, 0] = tiles_mat
    t[:, 4:8] = np.asarray(tiles_flags, '<u4').view(np.uint8).reshape(4096, 4)
    out += t.tobytes()
    out += struct.pack('<iIi3i3i3ii', 1, 0xAA0004, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    return bytes(out)


def write_sectors(U, V, flags, mats, mapdir, margin=1):
    allblock = sum(BLOCK0 << s for s in range(9))
    su0, su1 = U.min() // SECTOR - margin, U.max() // SECTOR + margin
    sv0, sv1 = V.min() // SECTOR - margin, V.max() // SECTOR + margin
    gF = np.full((MAP_LIMIT, MAP_LIMIT), allblock, np.uint32)  # [u, v]
    gM = np.zeros((MAP_LIMIT, MAP_LIMIT), np.uint8)
    ok = (U >= 0) & (V >= 0) & (U < MAP_LIMIT) & (V < MAP_LIMIT)
    gF[U[ok], V[ok]] = flags[ok]; gM[U[ok], V[ok]] = mats[ok]
    n = 0
    for sy in range(max(0, sv0), min(MAP_LIMIT // SECTOR - 1, sv1) + 1):
        for sx in range(max(0, su0), min(MAP_LIMIT // SECTOR - 1, su1) + 1):
            # tile index inside the sector = ly*64 + lx  (x = u, y = v)
            f = gF[sx * 64:(sx + 1) * 64, sy * 64:(sy + 1) * 64].T.reshape(-1)
            m = gM[sx * 64:(sx + 1) * 64, sy * 64:(sy + 1) * 64].T.reshape(-1)
            open(os.path.join(mapdir, f'{(sy << 26) | sx}.sec'), 'wb').write(sector_bytes(f, m))
            n += 1
    return n


def _ear_clip(pts):
    pts = list(pts)
    if len(pts) < 3:
        return []
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))
    idx = list(range(len(pts))) if area > 0 else list(range(len(pts)))[::-1]
    cross = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    tris, guard = [], 0
    while len(idx) > 3 and guard < 20000:
        guard += 1
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            if cross(pts[a], pts[b], pts[c]) <= 0:
                continue
            if any(cross(pts[a], pts[b], pts[p]) > 0 and cross(pts[b], pts[c], pts[p]) > 0 and cross(pts[c], pts[a], pts[p]) > 0
                   for p in idx if p not in (a, b, c)):
                continue
            tris.append((a, b, c)); idx.pop(k); break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return tris


def wall_mesh(walls, pl, img_h):
    """IE wall polygon -> vertical curtain on its baseline. Vertex (sx,sy) sits above ground point
    (sx, baseline_y(sx)) at height (baseline_y - sy)/cos(pitch): projects exactly onto the polygon with
    the baseline's depth (IE: actor behind wall iff beyond baseline). No baseline -> always in front."""
    verts, tris = [], []
    for w in walls:
        pts = w['points']
        if len(pts) < 3:
            continue
        if w['baseline']:
            (x0, y0), (x1, y1) = w['baseline']
        else:
            x0, x1, y0, y1 = 0, 1, img_h + 400, img_h + 400
        base = len(verts)
        for (sx, sy) in pts:
            yb = y0 if x1 == x0 else y0 + (y1 - y0) * (sx - x0) / (x1 - x0)
            gu, gv = pl.ie_to_tile(sx, yb)
            h = (yb - sy) * pl.scale / COS_ELEV
            # clipping_vs.hlsl, rotation 0, scale 1, instance at origin: world = (-x, z, -y)
            verts.append((-float(gu) * INCH_PER_TILE, -float(gv) * INCH_PER_TILE, float(h)))
        tris += [(base + a, base + b, base + c) for a, b, c in _ear_clip(pts)]
    return verts, tris


def dag_bytes(verts, tris):
    v = np.array(verts, np.float32).reshape(-1, 3)
    c = v.mean(0) if len(v) else np.zeros(3, np.float32)
    r = float(np.sqrt(((v - c) ** 2).sum(1)).max()) if len(v) else 0.0
    vtx_off = 24 + 16
    idx_off = vtx_off + 12 * len(v)
    return (struct.pack('<4fii', *c, r, 1, 24) + struct.pack('<4i', len(v), len(tris), vtx_off, idx_off)
            + v.tobytes() + np.array(tris, np.uint16).reshape(-1).tobytes())


def write_clipping(walls, pl, img_h, mapdir, clipdir, name):
    verts, tris = wall_mesh(walls, pl, img_h)
    os.makedirs(clipdir, exist_ok=True)
    chunks, cur_v, cur_t, remap = [], [], [], {}
    for t in tris:
        if len(cur_v) + 3 > 65000:
            chunks.append((cur_v, cur_t)); cur_v, cur_t, remap = [], [], {}
        nt = []
        for i in t:
            if i not in remap:
                remap[i] = len(cur_v); cur_v.append(verts[i])
            nt.append(remap[i])
        cur_t.append(tuple(nt))
    if cur_t:
        chunks.append((cur_v, cur_t))
    cgf = struct.pack('<i', len(chunks)); cif = struct.pack('<i', len(chunks))
    for k, (cv, ct) in enumerate(chunks):
        fn = f'{name}_{k}.dag'
        open(os.path.join(clipdir, fn), 'wb').write(dag_bytes(cv, ct))
        cgf += f'art\\clip\\{name}\\{fn}'.encode().ljust(260, b'\0')
        cif += struct.pack('<I7f', k, 0, 0, 0, 1, 1, 1, 0)
    open(os.path.join(mapdir, 'clipping.cgf'), 'wb').write(cgf)
    open(os.path.join(mapdir, 'clipping.cif'), 'wb').write(cif)
    return len(chunks), len(tris)


def write_pathnodes(U, V, kind, mapdir, spacing, link):
    """Seed nodes on a coarse grid of fully walkable tiles and link mutually visible ones.
    Temple+ then builds clearance.bin in game (debug.generate_clearance_file())."""
    walk_tile = (kind == 0).all((-1, -2))
    u0, v0 = int(U.min()), int(V.min())
    sub = np.zeros((walk_tile.shape[0] * 3, walk_tile.shape[1] * 3), bool)
    for i in range(3):
        for j in range(3):
            sub[i::3, j::3] = kind[..., i, j] == 0
    nodes = [(a, b) for a in range(spacing // 2, walk_tile.shape[0], spacing)
             for b in range(spacing // 2, walk_tile.shape[1], spacing) if walk_tile[a, b]]

    def clear(p, q):
        n = int(max(abs(p[0] - q[0]), abs(p[1] - q[1])) * 3) + 1
        for t in np.linspace(0, 1, n):
            if not sub[int((p[0] + (q[0] - p[0]) * t) * 3 + 1), int((p[1] + (q[1] - p[1]) * t) * 3 + 1)]:
                return False
        return True

    nb = {i: [] for i in range(len(nodes))}
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            if math.dist(nodes[i], nodes[j]) <= link and clear(nodes[i], nodes[j]):
                nb[i].append(j); nb[j].append(i)
    out = bytearray(struct.pack('<i', len(nodes)))
    for i, (a, b) in enumerate(nodes):
        out += struct.pack('<iIIffi', i, u0 + a, v0 + b, 0.0, 0.0, len(nb[i])) + struct.pack(f'<{len(nb[i])}i', *nb[i])
    open(os.path.join(mapdir, 'pathnode.pnd'), 'wb').write(out)
    return len(nodes)


def door_cell_masks(cells, pl, sr_shape):
    """ToEE tiles covered by IE impeded search-map cells -> {(u,v): Block mask of the covered subtiles}."""
    out = {}
    for cx, cy in cells:
        if not (0 <= cy < sr_shape[0] and 0 <= cx < sr_shape[1]):
            continue
        X0, Y0 = cx * SR_CELL_W, cy * SR_CELL_H
        us, vs = pl.ie_to_tile(np.array([X0, X0 + SR_CELL_W, X0, X0 + SR_CELL_W]), np.array([Y0, Y0, Y0 + SR_CELL_H, Y0 + SR_CELL_H]))
        for u in range(int(math.floor(us.min())), int(math.ceil(us.max()))):
            for v in range(int(math.floor(vs.min())), int(math.ceil(vs.max()))):
                for i in range(3):
                    for j in range(3):
                        X, Y = pl.tile_to_ie(u + (i + 0.5) / 3, v + (j + 0.5) / 3)
                        if X0 <= X < X0 + SR_CELL_W and Y0 <= Y < Y0 + SR_CELL_H:
                            out[(u, v)] = out.get((u, v), 0) | (BLOCK0 << (i + 3 * j))
    return out


def widen_open_door(door, radius, base_flags):
    """Give a ToEE mover room along the threshold, preserving every closed-state blocker."""
    rows = {(u, v): [u, v, base, opened, closed] for u, v, base, opened, closed in door['tiles']}
    x, y = door['loc'][:2]
    tx, ty = door['toggle_tile']
    dx, dy = 3 * (tx-x), 3 * (ty-y)
    length = max(abs(dx), abs(dy), 1)
    for step in range(-length, length + 1):
        cx = 3*x + 1 + round(dx * step / length)
        cy = 3*y + 1 + round(dy * step / length)
        for i in range(-radius, radius + 1):
            for j in range(-radius, radius + 1):
                if i*i + j*j > radius*radius:
                    continue
                u, sx = divmod(cx+i, 3)
                v, sy = divmod(cy+j, 3)
                bit = (BLOCK0 | FLY0) << (sx+3*sy)
                row = rows.get((u, v))
                if row is None:
                    row = [u, v, base_flags(u, v), 0, 0]
                removed = row[2] & bit
                if removed:
                    row[2] &= ~removed
                    row[4] |= removed
                    rows[u,v] = row
    door['tiles'] = [rows[key] for key in sorted(rows)]


def write_sequence_art(g, are, pl, outdir, name, bindings):
    """Export single-pose BAM cycles for scripted fixtures, at their ARE position."""
    from iegui import Bam
    art = {}
    for obj, variable in bindings.items():
        anim = next(a for a in are.animations if a['name'].lower() == obj.lower())
        bam = Bam(g.read(anim['bam'], 'bam'))
        poses = []
        for seq, cycle in enumerate(bam.cycles):
            if len(set(cycle)) != 1:
                raise ValueError('%s %s cycle %d requires animated playback' % (name, obj, seq))
            frame = cycle[0]
            image = Image.fromarray(bam.frames[frame])
            cx, cy = bam.centres[frame]
            left, top = pl.ie_to_canvas(anim['x'] - cx, anim['y'] - cy)
            size = tuple(max(1, round(s * pl.scale)) for s in image.size)
            if image.size != size:
                image = image.resize(size, Image.Resampling.LANCZOS)
            tex = 'art/ground/%s_doors/%s_%d.tga' % (name, anim['bam'].lower(), frame)
            image.save(os.path.join(outdir, tex))
            poses.append((tex, round(float(left)), round(float(top)), size[0], size[1]))
        art[obj.lower()] = (variable, poses)
    return art

def write_doors(g, are, wed, tis_for, pl, guidance, sr, bbox, outdir, name, doors_closed, door_clearance=None, use_toggle_point=(), sequence_art=None):
    """Per door: default state, ToEE position, per-tile blocking for both states (to switch at runtime), and the
    'faithful' extra: both WED tile variants as ground-overlay patches (TGA, canvas coords) for a runtime tile swap.
    Writes <AREA>_doors.json and art/ground/<AREA>_doors/*.tga (derived from the player's files: local only)."""
    tis = tis_for(wed.overlays[0]['tis'])
    U, V, flags_nod, _, _ = build_tile_grid(are.sr_nodoors, pl, guidance, bbox, are.sr_protect, are.lenient)
    u0, v0 = bbox[0], bbox[2]
    pdir = os.path.join(outdir, 'art', 'ground', name + '_doors')
    def base_flags(u, v):
        a, b = u - u0, v - v0
        if 0 <= a < flags_nod.shape[0] and 0 <= b < flags_nod.shape[1]:
            return int(flags_nod[a, b])
        return 0
    os.makedirs(pdir, exist_ok=True)
    closed_set = {n.lower() for n in doors_closed}
    doors = []
    for k, d in enumerate(are.doors):
        wd = next((w for w in wed.doors if w['name'].lower() == d['wed_id'].lower()), None)
        m_open = door_cell_masks(d['open_cells'], pl, sr.shape)
        m_closed = door_cell_masks(d['closed_cells'], pl, sr.shape)
        tiles = []
        for (u, v) in sorted(set(m_open) | set(m_closed)):
            tiles.append([u, v, base_flags(u, v), m_open.get((u, v), 0), m_closed.get((u, v), 0)])
        cells = d['closed_cells'] or d['open_cells']
        if cells:   # door object on the ground at the centre of its impeded cells
            px = np.mean([c[0] for c in cells]) * SR_CELL_W + SR_CELL_W / 2
            py = np.mean([c[1] for c in cells]) * SR_CELL_H + SR_CELL_H / 2
        else:
            x0, y0, x1, y1 = d['closed_bbox'] if d['closed_bbox'][0] != 65535 else d['open_bbox']
            px, py = (x0 + x1) / 2, y1
        u, v = pl.ie_to_tile(px, py); u, v = float(u), float(v)
        tu, tv = pl.ie_to_tile(*d['toggle_points'][0])
        patches = {}
        if wd and wd['cells']:
            for state in ('open', 'closed'):
                ct = door_cell_tiles(wed, tis, wd, state == 'closed')
                xs = [c[1] for c in ct]; ys = [c[2] for c in ct]
                X0, Y0, X1, Y1 = min(xs), min(ys), max(xs) + 64, max(ys) + 64
                img = np.zeros((Y1 - Y0, X1 - X0, 4), np.uint8)
                for _, x, y, t in ct:
                    img[y - Y0:y - Y0 + 64, x - X0:x - X0 + 64] = t
                fn = f'{d["wed_id"].lower()}_{state}.tga'
                Image.fromarray(img).save(os.path.join(pdir, fn))
                cx, cy = pl.ie_to_canvas(X0, Y0)
                patches[state] = dict(texture=f'art/ground/{name}_doors/{fn}', x=int(cx), y=int(cy), w=X1 - X0, h=Y1 - Y0)
        doors.append(dict(
            index=k, name=d['name'], wed_id=d['wed_id'], open=d['wed_id'].lower() not in closed_set,
            locked=bool(d['flags'] & 2), secret=bool(d['flags'] & 0x80), lock_difficulty=d['lock_difficulty'],
            key=d['key'], script=d['script'],
            loc=[int(math.floor(u)), int(math.floor(v)),
                 round((u - math.floor(u) - 0.5) * INCH_PER_TILE, 2), round((v - math.floor(v) - 0.5) * INCH_PER_TILE, 2)],
            toggle_tile=[int(tu), int(tv)], tiles=tiles, patches=patches,
            wed_primary_closed=bool(wd['closed']) if wd else None))
        radius = (door_clearance or {}).get(d['wed_id'].lower(), 0)
        if radius:
            widen_open_door(doors[-1], radius, base_flags)
        if d['wed_id'].lower() in use_toggle_point:
            # For deep gates, put the clickable portal at the original use point.
            # The WED art and both collision masks remain in their native positions.
            door = doors[-1]
            door['previous_loc'] = door['loc']
            door['loc'] = [int(tu), int(tv), round((tu % 1 - 0.5) * INCH_PER_TILE, 2),
                           round((tv % 1 - 0.5) * INCH_PER_TILE, 2)]
    json.dump(dict(area=name, doors=doors), open(os.path.join(outdir, f'{name}_doors.json'), 'w'), indent=1)
    # Python 2.7 data module for the Temple+ runtime (ie_doors.py)
    with open(os.path.join(outdir, f'ie_doors_{name.lower()}.py'), 'w') as f:
        f.write('# generated by ie2toee from the player\'s own IE install - do not distribute\n')
        f.write('DOORS = ' + repr(json.loads(json.dumps(doors))).replace("True", "1").replace("False", "0").replace("None", "0") + '\n')
        if sequence_art:
            f.write('SEQUENCE_ART = %r\n' % write_sequence_art(g, are, pl, outdir, name, sequence_art))
    return dict(count=len(doors), closed=sum(not x['open'] for x in doors), with_patches=sum(bool(x['patches']) for x in doors))


def _walkable(kind, bbox, a, b, strict=True):
    """tile (a, b) in the bbox-relative grid: all 9 subtiles walkable (strict) or the centre one plus >= 5 of 9."""
    if not (0 <= a < kind.shape[0] and 0 <= b < kind.shape[1]):
        return False
    k = kind[a, b]
    return bool((k == 0).all()) if strict else bool(k[1, 1] == 0 and (k == 0).sum() >= 5)


ARRIVAL_FAR_RADIUS = 16     # second-chance search radius (tiles) for an entrance with nothing walkable within 5


def arrival_tile(kind, bbox, u, v, radius=5):
    """(tile u, tile v, moved) where a party arriving at IE entrance (u, v) is put: the entrance's own tile if it is
    walkable, else the nearest walkable tile within `radius` tiles (fully walkable tiles first, then mostly walkable
    ones); (floor u, floor v, None) if there is none (the entrance stays where it is)."""
    iu, iv = int(math.floor(u)), int(math.floor(v))
    for strict in (True, False):
        best = None
        for du in range(-radius, radius + 1):
            for dv in range(-radius, radius + 1):
                d = math.hypot(iu + du + 0.5 - u, iv + dv + 0.5 - v)
                if d <= radius + 0.5 and _walkable(kind, bbox, iu + du - bbox[0], iv + dv - bbox[2], strict):
                    if best is None or d < best[0]:
                        best = (d, iu + du, iv + dv)
        if best:
            bu, bv = _fit_nearby(kind, bbox, u, v, best[1], best[2]) if strict else (best[1], best[2])
            return bu, bv, (bu, bv) != (iu, iv)
    return iu, iv, None


def _fit_nearby(kind, bbox, u, v, bu, bv, reach=2):
    """(bu, bv), or if a radius-25 mover does not fit at its centre (Temple+'s exact-point check, which fails strict
    paths to the arrival), the nearest fully walkable tile to the IE point within `reach` tiles of it where one does"""
    from ie_pathnodes import edge_dist, FIT_RADIUS
    S = kind.transpose(0, 2, 1, 3).reshape(kind.shape[0] * 3, kind.shape[1] * 3)
    room = lambda tu, tv: edge_dist(S, 3 * (tu - bbox[0]) + 1, 3 * (tv - bbox[2]) + 1)
    if room(bu, bv) >= FIT_RADIUS: return bu, bv
    c = [(math.hypot(bu + du + 0.5 - u, bv + dv + 0.5 - v), bu + du, bv + dv) for du in range(-reach, reach + 1)
         for dv in range(-reach, reach + 1) if _walkable(kind, bbox, bu + du - bbox[0], bv + dv - bbox[2])]
    c = [t for t in sorted(c) if room(t[1], t[2]) >= FIT_RADIUS]
    return (c[0][1], c[0][2]) if c else (bu, bv)


def _poly_dist(px, py, poly):
    """distance from a point to a polygon (0 inside; 1-2 point regions are points/segments)"""
    n = len(poly)
    if n >= 3:
        inside, j = False, n - 1
        for i in range(n):
            (xi, yi), (xj, yj) = poly[i], poly[j]
            if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        if inside:
            return 0.0
    best = 1e9
    for i in range(n if n > 1 else 1):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L)) if L else 0.0
        best = min(best, math.hypot(px - ax - t * dx, py - ay - t * dy))
    return best


def region_anchors(kind_open, bbox, regions, start, near=0.8, limit=6.0, avoid=None, doors=None, keep_off=()):
    """{region index: [tile u, tile v]} for the travel regions a party cannot get within `near` tiles of.
    ToEE critters have a body radius and the IE search map is coarser than the walls, so the party often cannot
    stand on (or next to) a region's polygon. The anchor is the fully walkable tile, reachable from `start` with
    every door open, nearest to the polygon (at most `limit` tiles away); the runtime also fires when a party
    member is within ~0.9 tile of the anchor (docs/travel.md). ToEE critters stand on 1/3-tile slots, up to ~0.8 tile
    from a tile's centre, so a region a tile centre is 'near' (<= 0.8) may still be out of reach: the convert passes
    near=-1 and gives every reachable travel region an anchor.
    The anchor also places the region's exit icon, so among the tiles within `limit` of the polygon it is the one
    nearest a target point: the centre of the door tiles (`doors` mask) within 3 tiles of the region, else the
    polygon's centroid. Being reachable from `start` and off the frames puts it on the party's side of the door.
    `keep_off`: entrance arrival tiles; an icon within 2 tiles of one hides under the arriving party."""
    from collections import deque
    walk = (kind_open == 0).all((-1, -2))
    su, sv = start[0] - bbox[0], start[1] - bbox[2]

    def reach(mask):
        if not (0 <= su < mask.shape[0] and 0 <= sv < mask.shape[1] and mask[su, sv]):
            return []
        seen = np.zeros(mask.shape, bool); seen[su, sv] = True
        q = deque([(su, sv)]); tiles = []
        while q:
            a, b = q.popleft(); tiles.append((a, b))
            for da in (-1, 0, 1):
                for db in (-1, 0, 1):
                    x, y = a + da, b + db
                    if 0 <= x < mask.shape[0] and 0 <= y < mask.shape[1] and mask[x, y] and not seen[x, y]:
                        seen[x, y] = True; q.append((x, y))
        return tiles

    # Fallback reachability on the 3x3 subtiles (8-connected), like ToEE pathing. An IE pier, ramp or gangway can join
    # the rest of the map only through partly walkable tiles, which the whole-tile flood above cannot cross (AR1000
    # To1011: the Churin pier was an island, the region got no anchor and its exit icon fell back to the polygon
    # centroid, a tile of the closed double door). Used only for regions the whole-tile search gives no anchor, so
    # anchors that already work stay where they are. Returns the fully walkable tiles, not in `excl`, whose 9 subtiles
    # are all reachable from `start`.
    sub_walk = (kind_open == 0).transpose(0, 2, 1, 3).reshape(kind_open.shape[0] * 3, kind_open.shape[1] * 3)

    def reach_sub(excl=None):
        if not (0 <= su < walk.shape[0] and 0 <= sv < walk.shape[1]) or not walk[su, sv] or (excl is not None and excl[su, sv]):
            return []
        m = sub_walk & ~np.repeat(np.repeat(excl, 3, 0), 3, 1) if excl is not None else sub_walk
        seen = np.zeros(m.shape, bool); s0 = (su * 3 + 1, sv * 3 + 1); seen[s0] = True
        q = deque([s0])
        while q:
            a, b = q.popleft()
            for da in (-1, 0, 1):
                for db in (-1, 0, 1):
                    x, y = a + da, b + db
                    if 0 <= x < m.shape[0] and 0 <= y < m.shape[1] and m[x, y] and not seen[x, y]:
                        seen[x, y] = True; q.append((x, y))
        full = seen.reshape(walk.shape[0], 3, walk.shape[1], 3).all((1, 3)) & walk
        if excl is not None:
            full &= ~excl
        return [(int(a), int(b)) for a, b in zip(*np.nonzero(full))]

    def nearest(tiles, r):
        return min(((_poly_dist(a + bbox[0] + 0.5, b + bbox[2] + 0.5, r['poly']), a + bbox[0], b + bbox[2]) for a, b in tiles),
                   default=None)

    every = reach(walk)
    door_t = [(a + bbox[0] + 0.5, b + bbox[2] + 0.5) for a, b in zip(*np.nonzero(doors))] if doors is not None else []

    def target(r):
        near_d = [t for t in door_t if _poly_dist(t[0], t[1], r['poly']) <= 3.0]
        pts = near_d or [tuple(p) for p in r['poly']]
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)

    def nearest_to(tiles, r):
        tx, ty = target(r); best = None
        for a, b in tiles:
            if any(abs(a + bbox[0] - ku) <= 2 and abs(b + bbox[2] - kv) <= 2 for ku, kv in keep_off):
                continue
            d = _poly_dist(a + bbox[0] + 0.5, b + bbox[2] + 0.5, r['poly'])
            if d <= limit:
                k = (math.hypot(a + bbox[0] + 0.5 - tx, b + bbox[2] + 0.5 - ty), d)
                if best is None or k < best[0]:
                    best = (k, (d, a + bbox[0], b + bbox[2]))
        return best and best[1]
    # keep the anchor off the door frames and on the near side of every door (a click on a blocked tile does not
    # move the party, and a tile behind a frame may be unreachable for ToEE pathing); fall back to any reachable tile
    clear = reach(walk & ~avoid) if avoid is not None else []
    if doors is not None:   # the icon may stand right in front of the frame: only the door's own tiles are excluded
        clear = reach(walk & ~doors) or clear
    out = {}; sub_clear = None
    for k, r in enumerate(regions):
        if r['type'] != 'travel':
            continue
        best = nearest_to(clear, r) if clear else None
        if os.environ.get('IE2TOEE_ANCHOR_DEBUG'):
            print('anchor %s target %.1f,%.1f doors %d -> %s' % (r.get('name'), target(r)[0], target(r)[1],
                  sum(_poly_dist(t[0], t[1], r['poly']) <= 3.0 for t in door_t), best))
        if not (best and best[0] <= limit):   # whole-tile search found nothing: retry on subtiles (see reach_sub)
            if sub_clear is None:
                sub_clear = (reach_sub(doors) if doors is not None else []) or (reach_sub(avoid) if avoid is not None else [])
            sub_best = nearest_to(sub_clear, r) if sub_clear else None
            if sub_best and sub_best[0] <= limit:
                best = sub_best
                if os.environ.get('IE2TOEE_ANCHOR_DEBUG'):
                    print('anchor %s: subtile fallback -> %s' % (r.get('name'), best))
        if not (best and best[0] <= limit):
            best = nearest(every, r)
        if not (best and best[0] <= limit):
            best = nearest(reach_sub(), r)
        if best and near < best[0] <= limit:   # (near < 0: every region)
            out[k] = [int(best[1]), int(best[2])]
    return out


def _win(m, r, op):
    """min/max of a bool mask over a (2r+1)^2 square window (out of bounds counts as False)."""
    p = np.pad(m, r, constant_values=False)
    out = np.ones_like(m) if op == 'min' else np.zeros_like(m)
    H, W = m.shape
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            w = p[dy:dy + H, dx:dx + W]
            out = (out & w) if op == 'min' else (out | w)
    return out


def widen_narrow(sr, guidance, cells):
    """Grow walkable search-map cells that lie in corridors narrower than 2*cells+1 into neighbouring flyover cells,
    copying the corridor's own value (so the footstep material follows). Returns (new sr, cells changed)."""
    kind_of = {int(k): w for k, (w, m) in guidance['searchmap'].items()}
    walk = np.vectorize(lambda v: kind_of.get(int(v)) == 'walk')(sr)
    fly = np.vectorize(lambda v: kind_of.get(int(v)) == 'flyover')(sr)
    narrow = walk & ~_win(_win(walk, cells, 'min'), cells, 'max')
    out = sr.copy(); src = np.where(narrow, sr.astype(np.int16), -1); n = 0
    for _ in range(cells):
        p = np.pad(src, 1, constant_values=-1); H, W = src.shape; nxt = src.copy()
        for dy in range(3):
            for dx in range(3):
                nb = p[dy:dy + H, dx:dx + W]
                take = (nxt < 0) & (nb >= 0) & fly
                nxt[take] = nb[take]
        grow = (src < 0) & (nxt >= 0)
        out[grow] = nxt[grow]; n += int(grow.sum()); src = nxt
    return out, n


def load_area(game, area, guidance, closed_doors=False):
    g = IEGame(game) if isinstance(game, str) else game
    are = Are(g.read(area, 'are'))
    wed = Wed(g.read(are.wed, 'wed'))

    def tis_for(name):
        night = name.upper().endswith('N') and len(name) > 6
        loader = lambda page: decode_pvrz(g.read(f'{name[0]}{name[2:6]}{"N" if night else ""}{page:02d}', 'pvrz'))
        return Tis(g.read(name, 'tis'), loader)
    ag = guidance.get('areas', {}).get(area.upper(), {})
    # Door state: ARE flag bit0 = open. Default: bake each door in its ARE state (closed_doors=True forces all closed).
    if closed_doors:
        doors_closed = [d['wed_id'] for d in are.doors]
    else:
        doors_closed = [d['wed_id'] for d in are.doors if not (d['flags'] & 1)]
    over = ag.get('door_state', {})   # {"DOOR1": "open"|"closed"}
    doors_closed = [n for n in doors_closed if over.get(n.upper(), 'closed') == 'closed'] + \
                   [n for n, st in over.items() if st == 'closed' and n not in doors_closed]
    tis = tis_for(wed.overlays[0]['tis'])
    ov = {k: tis_for(o['tis']) for k, o in enumerate(wed.overlays) if k and o['tis'] and g.exists(o['tis'], 'tis')}
    img = render_background(wed, tis, ov, doors_closed)
    sr = load_index_bmp(g.read(area + 'SR', 'bmp'))
    sr_nodoors = sr.copy()
    # bake the default state's impeded cells (IE blocks them at runtime) into the search map
    sr = sr.copy()
    closed_set = {n.lower() for n in doors_closed}
    for d in are.doors:
        cells = d['closed_cells'] if d['wed_id'].lower() in closed_set else d['open_cells']
        for cx, cy in cells:
            if 0 <= cy < sr.shape[0] and 0 <= cx < sr.shape[1]:
                sr[cy, cx] = DOOR_BLOCK_VALUE
    are.sr_nodoors = sr_nodoors
    # door cells (either state) are never shaved by the lenient edges (build_tile_grid): the runtime switches them
    are.sr_protect = np.zeros(sr.shape, bool)
    for d in are.doors:
        for cx, cy in list(d['open_cells']) + list(d['closed_cells']):
            if 0 <= cy < sr.shape[0] and 0 <= cx < sr.shape[1]:
                are.sr_protect[cy, cx] = True
    are.lenient = int(ag.get('edge_leniency', guidance.get('edge_leniency', 0)))
    wn = ag.get('widen_narrow', guidance.get('widen_narrow', 0)) if are.area_type & 1 else 0
    are.widened = 0
    if wn:
        sr, are.widened = widen_narrow(sr, guidance, wn)
    for x, y, w, h, val in ag.get('searchmap_fix', []):
        sr = sr.copy(); sr[y:y + h, x:x + w] = val
    return g, are, wed, img, sr, doors_closed, tis_for


def convert(game, area, outdir, map_id, ground_id, guidance, preview=False, closed_doors=False):
    g, are, wed, img, sr, doors_closed, tis_for = load_area(game, area, guidance, closed_doors)
    W, H = wed.size_px
    ag = guidance.get('areas', {}).get(area.upper(), {})
    pl = Placement(W, H, guidance.get('scale', 1.0), ag.get('placement', guidance.get('placement')), ag.get('cal', guidance.get('cal', (0, 0))))
    name = guidance.get("map_name_prefix", "") + area.upper()   # prefix keeps folders of different IE games apart (IWD AR1000 vs IWD2 AR1000)
    mapdir = os.path.join(outdir, 'maps', name)
    os.makedirs(mapdir, exist_ok=True)
    report = dict(area=name, are_version=are.version, size_px=[W, H], canvas_offset=[pl.cx, pl.cy])
    report['ground_tiles'] = write_ground(img, pl, os.path.join(outdir, 'art', 'ground', name), guidance['jpeg_quality'])
    report['townmap_tiles'] = write_townmap(img, pl, os.path.join(outdir, 'townmap', str(map_id)), guidance['jpeg_quality'])
    if are.has_night and g.exists(are.wed + 'N', 'wed'):
        wn = Wed(g.read(are.wed + 'N', 'wed'))
        report['night_tiles'] = write_ground(render_background(wn, tis_for(wn.overlays[0]['tis']), None, doors_closed), pl,
                                             os.path.join(outdir, 'art', 'ground', name + '_night'), guidance['jpeg_quality'])
    bbox = pl.tile_bbox()
    U, V, flags, mats, kind = build_tile_grid(sr, pl, guidance, bbox, are.sr_protect, are.lenient)
    # per-map hand overrides (ie_overrides.py, overrides/<game>/<AREA>/): Temple+ DM tile edits on top of the baked
    # search map + "searchmap_fix", minus the door bits the runtime switches (as the in-game tile editor protects them)
    import ie_overrides
    ovr = guidance.get('overrides_dir')
    tile_edits = ie_overrides.load_tile_edits(ovr, name, warn=lambda m: print('warning: ' + m, file=sys.stderr)) if ovr else []
    door_bits = ie_overrides.door_bits(are.doors, door_cell_masks, pl, sr.shape) if tile_edits else {}

    def edited(grid):   # build_tile_grid() result with the same tile edits applied (flags + subtile kinds)
        if tile_edits:
            ie_overrides.apply_tile_edits(tile_edits, bbox, grid[2], grid[4], door_bits)
        return grid
    if tile_edits:
        report['tile_edits'] = ie_overrides.apply_tile_edits(tile_edits, bbox, flags, kind, door_bits)
        if report['tile_edits']['stale']:
            print('warning: %s: %d tile edit(s) were painted on a tile that converts differently now (applied anyway)'
                  % (name, report['tile_edits']['stale']), file=sys.stderr)
    report['tile_bbox'] = bbox
    report['sectors'] = write_sectors(U, V, flags, mats, mapdir)
    report['walkable_subtiles'] = int((kind == 0).sum())
    report['widened_cells'] = are.widened
    nclip, ntri = write_clipping(wed.walls, pl, H, mapdir, os.path.join(outdir, 'art', 'clip', name), name)
    report['clipping'] = dict(meshes=nclip, triangles=ntri, wall_polygons=len(wed.walls))
    from audit_wed_occlusion import warn_converted_walls
    warn_converted_walls(wed.walls, name)
    report['pathnodes'] = write_pathnodes(U, V, kind, mapdir, guidance['pathnode_spacing_tiles'], guidance['pathnode_link_tiles'])
    open(os.path.join(mapdir, 'map.prp'), 'wb').write(struct.pack('<iiQQ', ground_id, 0, MAP_LIMIT, MAP_LIMIT))
    open(os.path.join(mapdir, 'global.lit'), 'wb').write(struct.pack('<2i3f3f2f3f', 1, 3, 1.5, 1.5, 1.5, 0, 0, 0, -0.6324094, -0.7746344, 0, 0, 0))
    open(os.path.join(mapdir, 'fog.col'), 'wb').write(struct.pack('<2i', 671088640, 1056964608))
    open(os.path.join(mapdir, 'gmesh.gmf'), 'wb').write(struct.pack('<i', 0))
    open(os.path.join(mapdir, 'gmesh.gmi'), 'wb').write(struct.pack('<i', 0))
    open(os.path.join(mapdir, 'mapinfo.txt'), 'w').write('')
    report['doors'] = write_doors(g, are, wed, tis_for, pl, guidance, sr, bbox, outdir, name, doors_closed,
                                  ag.get('door_clearance_subtiles'), ag.get('doors_at_toggle_point', ()), ag.get('sequence_art'))
    # start = first entrance that lands on a walkable tile
    def tl(x, y):
        u, v = pl.ie_to_tile(x, y); return [round(float(u), 2), round(float(v), 2)]
    start = None
    for e in are.entrances + [dict(x=W // 2, y=H // 2)]:
        u, v = tl(e['x'], e['y'])
        a, b = int(u) - bbox[0], int(v) - bbox[2]
        if 0 <= a < kind.shape[0] and 0 <= b < kind.shape[1] and (kind[a, b] == 0).all():
            start = (int(u), int(v)); break
    start = start or tuple(int(t) for t in tl(W // 2, H // 2))
    report['start_tile'] = start
    open(os.path.join(mapdir, 'startloc.txt'), 'w').write(f'{start[0]}\r\n{start[1]}\r\n')
    flags_s = ['Flag: OUTDOOR'] if are.area_type & 1 else []
    if 'night_tiles' in report:
        flags_s.append('Flag: DAYNIGHT_XFER')
    sn = ['# art/ground/ground.mes', f'{{{ground_id}}}{{{name}}}']
    # The terrain system switches to groundId+1000 whenever it is night, even without DAYNIGHT_XFER,
    # so always provide the night id (falls back to the day art).
    sn.append(f'{{{ground_id + 1000}}}{{{name}_night}}' if 'night_tiles' in report else f'{{{ground_id + 1000}}}{{{name}}}')
    sn += ['# rules/MapList.mes', f'{{{map_id}}}{{{name}, {start[0]}, {start[1]}' + ''.join(', ' + f for f in flags_s) + '}',
           '# mes/map_names.mes', f'{{{map_id}}}{{{name}}}']
    open(os.path.join(outdir, f'{name}_snippets.txt'), 'w').write('\n'.join(sn) + '\n')
    def _arrival(e):
        u, v = tl(e['x'], e['y'])
        au, av, moved = arrival_tile(kind, bbox, u, v)
        if moved is None:       # an entrance inside solid rock (IWD2 AR5101 FR5102): take the nearest walkable tile further out
            au, av, moved = arrival_tile(kind, bbox, u, v, radius=ARRIVAL_FAR_RADIUS)
            if moved is None:
                print(f'warning: {name} entrance {e["name"]} has no walkable tile within {ARRIVAL_FAR_RADIUS} tiles', file=sys.stderr)
            else:
                print(f'note: {name} entrance {e["name"]} is not walkable; arrival moved to the nearest walkable tile ({au}, {av}), '
                      f'beyond the usual 5 tiles', file=sys.stderr)
        return dict(arrival=[au, av], arrival_moved=bool(moved))
    regions_t = [dict(r, poly=[tl(*p) for p in r['poly']]) for r in are.regions]
    sr_open = are.sr_nodoors.copy()          # every door open: what a party can reach once it has opened the doors
    for d in are.doors:
        for cx, cy in d['open_cells']:
            if 0 <= cy < sr_open.shape[0] and 0 <= cx < sr_open.shape[1]:
                sr_open[cy, cx] = DOOR_BLOCK_VALUE
    kind_open = edited(build_tile_grid(sr_open, pl, guidance, bbox, are.sr_protect, are.lenient))[4]    # (tile edits too: only doors differ)
    kind_nod = edited(build_tile_grid(are.sr_nodoors, pl, guidance, bbox, are.sr_protect, are.lenient))[4]
    dt = ((kind != kind_nod) | (kind_open != kind_nod)).any((-1, -2))          # tiles a door changes
    near_door = dt.copy()
    for da in (-1, 0, 1):
        for db in (-1, 0, 1):
            near_door |= np.roll(np.roll(dt, da, 0), db, 1)
    anchors = region_anchors(kind_open, bbox, regions_t, start, near=-1, avoid=near_door, doors=dt,
                             keep_off=[_arrival(e)['arrival'] for e in are.entrances])   # every travel region
    for k, a in anchors.items():
        regions_t[k]['anchor'] = a
    for r in regions_t:   # per-area "anchor_fix": {region name: [u, v]} pins a region's travel anchor + exit icon by hand
        if r.get('name') in ag.get('anchor_fix', {}):
            r['anchor'] = list(ag['anchor_fix'][r['name']])
    objs = dict(
        placement=dict(canvas_offset=[pl.cx, pl.cy], scale=pl.scale, cal=[pl.calx - CAL_X0, pl.caly - CAL_Y0]),
        entrances=[dict(e, toee=tl(e['x'], e['y']), **_arrival(e)) for e in are.entrances],
        actors=[dict(a, toee=tl(a['x'], a['y'])) for a in are.actors],
        containers=[dict(c, toee=list(ag.get('container_fix', {}).get(c['name'], tl(c['x'], c['y']))), poly=[tl(*p) for p in c['poly']])
                    for c in are.containers],   # per-area "container_fix": {name: [u, v]} places a container by hand
        regions=regions_t,
        doors=[dict(d, wed=next((dict(cells=len(w['cells']), closed_polys=len(w['closed_polys'])) for w in wed.doors
                                 if w['name'].lower() == d['wed_id'].lower()), None)) for d in are.doors],
        animations=[dict(a, toee=tl(a['x'], a['y'])) for a in are.animations])
    objs["name_prefix"] = guidance.get("map_name_prefix", "")   # ie_exits.py prefixes destination areas the same way
    json.dump(objs, open(os.path.join(outdir, f'{name}_objects.json'), 'w'), indent=1)
    if preview:
        Y, X = np.mgrid[0:H, 0:W]
        val = sr[np.clip(Y // SR_CELL_H, 0, sr.shape[0] - 1), np.clip(X // SR_CELL_W, 0, sr.shape[1] - 1)]
        kk = np.ones_like(val, np.int8)
        for k, (what, _) in guidance['searchmap'].items():
            kk[val == int(k)] = {'walk': 0, 'block': 1, 'flyover': 2}[what]
        ov = img[..., :3].astype(np.float32)
        ov[kk == 1] = ov[kk == 1] * 0.45 + np.array([255, 0, 0]) * 0.55
        ov[kk == 2] = ov[kk == 2] * 0.45 + np.array([0, 80, 255]) * 0.55
        pim = Image.fromarray(ov.astype(np.uint8)); d = ImageDraw.Draw(pim)
        for w in wed.walls:
            if len(w['points']) > 1:
                d.line(w['points'] + w['points'][:1], fill=(255, 255, 0), width=2)
            if w['baseline']:
                d.line(list(w['baseline']), fill=(0, 255, 0), width=3)
        for e in are.entrances:
            d.ellipse([e['x'] - 6, e['y'] - 6, e['x'] + 6, e['y'] + 6], outline=(255, 255, 255), width=2)
        pim.save(os.path.join(outdir, f'{name}_preview.png'))
    json.dump(report, open(os.path.join(outdir, f'{name}_report.json'), 'w'), indent=1)
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--game', required=True); ap.add_argument('--area', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--map-id', type=int, default=5012); ap.add_argument('--ground-id', type=int, default=900)
    ap.add_argument('--guidance'); ap.add_argument('--preview', action='store_true')
    ap.add_argument('--closed-doors', action='store_true')
    ap.add_argument('--overrides', help='per-map override folder (overrides/<game>, holding <AREA>/*.json Temple+ DM tile '
                    'edits; see overrides/README.md). Off by default: IE games share area names (IWD and IWD2 AR1000)')
    a = ap.parse_args()
    guid = json.loads(json.dumps(DEFAULT_GUIDANCE))
    if a.guidance:
        guid.update(json.load(open(a.guidance)))
    if a.overrides:
        guid['overrides_dir'] = os.path.abspath(a.overrides)
    print(json.dumps(convert(a.game, a.area, a.out, a.map_id, a.ground_id, guid, a.preview, a.closed_doors), indent=1))


if __name__ == '__main__':
    main()

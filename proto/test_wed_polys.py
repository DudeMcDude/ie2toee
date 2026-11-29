"""WED wall-polygon flag handling (no IE game data)."""
import struct
import unittest

from ieformats import (
    WED_COVER_ANIMATIONS, WED_HOVERING, WED_SEMI_TRANSPARENT, WED_SHADE, Wed, wed_outline,
)


def _outline(flags, pts, mode='new'):
    """Replicate current and pre-fix baseline stripping for tests."""
    pts = list(pts)
    base = None
    if mode == 'old':
        if flags & 2 and len(pts) >= 2:
            base, pts = (pts[0], pts[1]), pts[2:]
        elif flags & 1 and len(pts) >= 2:
            base = (pts[0], pts[1])
        return base, pts
    return wed_outline(pts, flags)


# Synthetic hovering wall: 2 baseline verts + a 4-point cap. Shade wall: a 4-point silhouette.
HOVER_PTS = [(10, 100), (50, 100), (0, 20), (0, 30), (60, 30), (60, 20)]
SHADE_PTS = [(10, 100), (30, 100), (30, 20), (10, 20)]
HOVER_FLAGS = WED_SHADE | WED_HOVERING | WED_COVER_ANIMATIONS  # 13
SHADE_FLAGS = WED_SHADE | WED_COVER_ANIMATIONS  # 9


def pack_wed(polygons):
    """Minimal WED V1.3: 1x1 overlay, no doors, walls = [(flags, points), ...]."""
    n = len(polygons)
    header_size, overlay_size, tile_size, secondary_size, poly_size = 32, 24, 10, 20, 18
    ooff = header_size
    tmoff = ooff + overlay_size
    shoff = tmoff + tile_size
    poff = shoff + secondary_size
    voff = poff + n * poly_size
    verts = b''.join(struct.pack('<hh', *p) for _, pts in polygons for p in pts)
    wgoff = pioff = doff = dtoff = voff + len(verts)
    polys = b''
    first = 0
    for flags, pts in polygons:
        xs = [p[0] for p in pts] or [0]
        ys = [p[1] for p in pts] or [0]
        polys += struct.pack('<IIBbHHHH', first, len(pts), flags, 0, min(xs), max(xs), min(ys), max(ys))
        first += len(pts)
    parts = [
        b'WED V1.3',
        struct.pack('<6I', 1, 0, ooff, shoff, doff, dtoff),
        struct.pack('<HH8sHHII', 1, 1, b'ARTEST\0\0', 0, 0, tmoff, tmoff),
        struct.pack('<HHHB', 0, 0, 0xFFFF, 0) + b'\0\0\0',
        struct.pack('<5I', n, poff, voff, wgoff, pioff),
        polys,
        verts,
    ]
    return b''.join(parts)


class WedOutlineTest(unittest.TestCase):
    def test_hovering_strips_baseline_from_outline(self):
        base, pts = wed_outline(HOVER_PTS, HOVER_FLAGS)
        self.assertEqual(base, (HOVER_PTS[0], HOVER_PTS[1]))
        self.assertEqual(pts, HOVER_PTS[2:])
        self.assertEqual(len(pts), 4)

    def test_shade_keeps_baseline_in_outline(self):
        base, pts = wed_outline(SHADE_PTS, SHADE_FLAGS)
        self.assertEqual(base, (SHADE_PTS[0], SHADE_PTS[1]))
        self.assertEqual(pts, SHADE_PTS)

    def test_semi_transparent_is_not_hovering(self):
        # The pre-fix parser treated bit 1 as hovering and would have dropped the first two points.
        flags = WED_SHADE | WED_SEMI_TRANSPARENT
        base, pts = wed_outline(HOVER_PTS, flags)
        self.assertEqual(base, (HOVER_PTS[0], HOVER_PTS[1]))
        self.assertEqual(pts, HOVER_PTS)
        old_base, old_pts = _outline(flags, HOVER_PTS, 'old')
        self.assertEqual(old_pts, HOVER_PTS[2:])

    def test_hovering_without_shade_still_strips(self):
        flags = WED_HOVERING
        base, pts = wed_outline(HOVER_PTS, flags)
        self.assertEqual(base, (HOVER_PTS[0], HOVER_PTS[1]))
        self.assertEqual(pts, HOVER_PTS[2:])

    def test_short_polygon_is_safe(self):
        self.assertEqual(wed_outline([], HOVER_FLAGS), (None, []))
        self.assertEqual(wed_outline([(1, 2)], HOVER_FLAGS), (None, [(1, 2)]))
        base, pts = wed_outline([(1, 2), (3, 4)], HOVER_FLAGS)
        self.assertEqual(base, ((1, 2), (3, 4)))
        self.assertEqual(pts, [])


class WedParserTest(unittest.TestCase):
    def test_parser_uses_bit2_not_bit1(self):
        data = pack_wed([
            (HOVER_FLAGS, HOVER_PTS),
            (SHADE_FLAGS, SHADE_PTS),
            (WED_SHADE | WED_SEMI_TRANSPARENT, SHADE_PTS),
        ])
        wed = Wed(data)
        self.assertEqual(len(wed.walls), 3)
        hover, shade, semi = wed.walls
        self.assertEqual(hover['flags'], HOVER_FLAGS)
        self.assertEqual(hover['baseline'], (HOVER_PTS[0], HOVER_PTS[1]))
        self.assertEqual(hover['points'], HOVER_PTS[2:])
        self.assertEqual(shade['points'], SHADE_PTS)
        self.assertEqual(shade['baseline'], (SHADE_PTS[0], SHADE_PTS[1]))
        # bit 1 must not strip
        self.assertEqual(semi['points'], SHADE_PTS)
        self.assertEqual(semi['baseline'], (SHADE_PTS[0], SHADE_PTS[1]))


if __name__ == '__main__':
    unittest.main()

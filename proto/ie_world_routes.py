"""Read the named arrival entrances for two-way travel from the player's world map."""
import struct

SHAENGARNE = ('AR2000', 'AR2001', 'AR2002', 'AR2100', 'AR2101', 'AR2102')
FORTRESS = ('AR3000', 'AR3001', 'AR3002', 'AR3100', 'AR3101')
ICE_TEMPLE = ('AR4000', 'AR4100', 'AR4101', 'AR4102')
CH3_WORLD_ROUTES = (('AR5000', 'AR5001'), ('AR5001', 'AR5000'), ('AR5000', 'AR5005'), ('AR5005', 'AR5000'),
                    ('AR5000', 'AR5004'), ('AR5004', 'AR5000'))
# WMAP2 lists no AR5004 links of its own: the village arrival is its FR5001, and the exit icon in the village is
# the shared FR5001 anchor (the same tile the Fell Wood and River Caves routes use).
CH3_FALLBACKS = {('AR5000', 'AR5004'): ('FR5001', None), ('AR5004', 'AR5000'): (None, 'FR5001')}
# Chapter 3 (AR5000 Wandering Village is already appended above): Fell Wood + its wisp maze, Cold Marshes, River Caves
CHAPTER3 = ('AR5001', 'AR5002', 'AR5004', 'AR5005') + tuple('AR50%d' % n for n in range(10, 31)) + ('AR5100', 'AR5101', 'AR5102')


def add_world_routes(data, game):
    prefix = 'I2' if 'I2AR1000' in data else ''
    if prefix:
        first, second, gate = 'AR1200', 'AR2000', 'AR2000_Revealed'
    else:
        first, second, gate = 'AR2000', 'AR2100', None
    if any(prefix + name not in data for name in (first, second)):
        return
    buf = game.read('worldmap', 'wmp')
    sheet_count, first_sheet = struct.unpack_from('<II', buf, 8)

    def resref(offset, length):
        return buf[offset:offset + length].split(b'\0')[0].decode('ascii').upper()

    # every world-map sheet (WMAP1 = Targos..Horde Fortress, WMAP2 = Wandering Village..Black Raven Monastery)
    sheets = []
    for n in range(sheet_count):
        header = first_sheet + n * 184
        count, areas, links = struct.unpack_from('<III', buf, header + 32)
        sheets.append(([resref(areas + i * 240, 8) for i in range(count)], areas, links))
    exits = {}

    def arrival(src, dst):
        for names, areas, links in sheets:
            if src not in names:
                continue
            offset = areas + names.index(src) * 240 + 80
            for direction in range(4):
                start, size = struct.unpack_from('<II', buf, offset + direction * 8)
                for i in range(start, start + size):
                    pos = links + i * 216
                    target, = struct.unpack_from('<I', buf, pos)
                    if names[target] == dst:
                        return resref(pos + 4, 32), 4 * struct.unpack_from('<I', buf, pos + 36)[0]
        raise ValueError('Missing world map link from %s to %s' % (src, dst))

    routes = [(first, second, gate), (second, first, None)]
    if prefix and prefix + 'AR3000' in data:
        routes.extend([(first, 'AR3000', 'AR3000_Revealed'), ('AR3000', first, None)])
    if prefix and all(prefix + name in data for name in ('AR5000', 'AR5001')):
        # Chapter 3 hub: the Wandering Village's world map (WMAP2). Two-way links only exist for the Fell Wood
        # (AR5001) and the River Caves (AR5005); the Cold Marshes (AR5004) is entered from the village but has
        # no link back, so its return trip reuses the village's own entrance (see CH3_FALLBACKS below).
        routes.extend([(a, b, None) for a, b in CH3_WORLD_ROUTES if prefix + a in data and prefix + b in data])
    for index, (src, dst, required) in enumerate(routes):
        fallback = CH3_FALLBACKS.get((src, dst))
        try:
            (src_entry, _), (dst_entry, hours) = arrival(dst, src), arrival(src, dst)
        except ValueError:
            if not fallback:
                raise
            # one side of the pair has no WMAP link: take the missing entrance from the fallback table and the
            # trip time from the link that does exist
            try:
                src_entry, hours = arrival(dst, src)
                dst_entry = fallback[1]
            except ValueError:
                dst_entry, hours = arrival(src, dst)
                src_entry = fallback[0]
        source, target = data[prefix + src], data[prefix + dst]
        anchor = source['entrances'][src_entry][:2]
        if dst_entry not in target['entrances']:
            raise ValueError('%s has no world map entrance %s' % (dst, dst_entry))
        source['regions'].append(dict(name='WorldMapTo' + dst, anchor=anchor, poly=[],
                                      dest_area=prefix + dst, dest_entrance=dst_entry,
                                      dest_map=target['map'], world_jump=1800 + index,
                                      world_icon=exits.setdefault((src, src_entry), 1800 + index), travel_hours=hours,
                                      requires_global=required))

#!/usr/bin/env python3
"""Offline test of the Easthaven travel code: ie2toee.arrival_tile, ie_exits.collect and runtime/ie_travel.py against a
mock Temple+ game (no IE data, no game needed):   python3 test_travel.py"""
import json, os, sys, tempfile, types
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'runtime')]

# ---- mock Temple+ ---------------------------------------------------------------------------------------------
def location_from_axis(x, y): return x | (y << 32)
def location_to_axis(l): return l & 0xFFFFFFFF, l >> 32

class Obj(object):
    def __init__(self, name, x, y, mp):
        self.name, self.location, self.map, self.off_x, self.off_y = name, location_from_axis(x, y), mp, 0.0, 0.0
        self.floats = []
    def float_text_line(self, s, c=0): self.floats.append(s)

class Game(object):
    def __init__(self): self.party, self.events, self.teleports = [], [], []
    @property
    def leader(self): return self.party[0]
    def timeevent_add(self, fn, args, ms, real=0): self.events.append((fn, args))
    def fade_and_teleport(self, t, tb, mv, mp, x, y):
        self.teleports.append((mp, x, y))
        for i, o in enumerate(self.party):          # the engine spreads the party around the target; same map for all
            o.map, o.location = mp, location_from_axis(x + i % 2, y + i // 2)
game = Game()
toee = types.ModuleType('toee'); toee.game = game
toee.location_from_axis, toee.location_to_axis = location_from_axis, location_to_axis
sys.modules['toee'] = toee
clock = [1000.0]
class Time(object):
    @staticmethod
    def time(): return clock[0]

# ---- test data: exterior TOWN with exits to interior ROOM and to an unconverted area (the preview's map ids) -------
from ie2toee_preview import MAP_ID as TOWN
ROOM = TOWN + 1
data = types.ModuleType('ie_travel_data')
data.AREAS = {
 'AR1000': dict(map=TOWN, entrances={'FR1001': [100, 100, 0]}, regions=[
    dict(name='To1001', poly=[[110, 90], [114, 90], [114, 94], [110, 94]], dest_area='AR1001', dest_entrance='FR1000', dest_map=ROOM),
    dict(name='To1003', poly=[[300, 300], [302, 300], [302, 302], [300, 302]], anchor=[305, 300], dest_area='AR1001', dest_entrance='FR1000', dest_map=ROOM),
    dict(name='To1200', poly=[[50, 50], [54, 50]], dest_area='AR1200', dest_entrance='FR1000', dest_map=0)]),
 'AR1001': dict(map=ROOM, entrances={'FR1000': [200, 200, 0]}, regions=[
    dict(name='To1000', poly=[[200, 205], [204, 205], [204, 207], [200, 207]], dest_area='AR1000', dest_entrance='FR1001', dest_map=TOWN)])}
data.BY_MAP = dict((a['map'], n) for n, a in data.AREAS.items())
sys.modules['ie_travel_data'] = data
attached = []
doors = types.ModuleType('ie_doors'); doors.start = lambda area: attached.append(area) or 2
sys.modules['ie_doors'] = doors
sys.modules['ie_doors_ar1001'] = types.ModuleType('ie_doors_ar1001')
sys.modules['ie_bake_ar1000'] = types.ModuleType('ie_bake_ar1000')   # exterior is baked, interior is not

import ie_travel as T
T.time = Time
T.LOG[0] = None
T._log = lambda s: None

fails = []
def check(name, cond):
    print(('PASS ' if cond else 'FAIL ') + name)
    if not cond: fails.append(name)

def run_events(n=1):
    for _ in range(n):
        clock[0] += 0.25
        ev, game.events = game.events, []
        for fn, args in ev: fn(*args)

def put_party(mp, x, y):
    for i, o in enumerate(game.party): o.map, o.location = mp, location_from_axis(x + i, y)

# 1. geometry
sq = [[0, 0], [4, 0], [4, 4], [0, 4]]
check('inside polygon', T.near_region(2, 2, sq))
check('within 0.8 of polygon edge', T.near_region(4.7, 2, sq) and not T.near_region(4.9, 2, sq))
check('2-point region is a segment', T.near_region(52, 50.5, [[50, 50], [54, 50]]) and not T.near_region(52, 52, [[50, 50], [54, 50]]))

# 2. polling never moves the party (exit icons do the travel now), interiors still get their doors on arrival
game.party[:] = [Obj('pc%d' % i, 0, 0, TOWN) for i in range(3)]
put_party(TOWN, 112, 92)
check('start() starts one poll', T.start() == 1 and len(game.events) == 1)
check('start() twice does not double-start', T.start() == 0 and len(game.events) == 1)
run_events(3); put_party(TOWN, 100, 100); run_events(2); put_party(TOWN, 111, 92); run_events(3)
put_party(TOWN, 305, 300); run_events(2); put_party(TOWN, 52, 50); run_events(2)
check('standing in / next to travel regions never teleports', not game.teleports and not game.leader.floats)
put_party(ROOM, 201, 206); run_events(2)
check('doors attached on arrival in the unbaked interior', attached == ['AR1001'])

# 3. exit icons (ie_exiticons): icon tile inside the polygon, jump point = destination arrival tile
import ie_exiticons as X
check('icon at the centroid when it is inside', X.icon_tile([[0, 0], [4, 0], [4, 4], [0, 4]]) == (2, 2))
L = [[0, 0], [6, 0], [6, 1], [1, 1], [1, 6], [0, 6]]          # L shape: centroid outside
u, v = X.icon_tile(L)
check('icon falls back to the nearest inside tile', X.inside(u + .5, v + .5, L))
ar = {'AR1000': dict(map=TOWN, entrances={'FR1001': [100, 100, 0]}, regions=[dict(name='To1001', poly=[[0, 0], [4, 0], [4, 4], [0, 4]], dest_area='AR1001', dest_entrance='FR1000', dest_map=ROOM),
                                                                                dict(name='To9', poly=[[0, 0], [1, 1]], dest_area='AR1200', dest_entrance='X', dest_map=0)]),
      'AR1001': dict(map=ROOM, entrances={'FR1000': [200, 200, 0]}, regions=[dict(name='To1000', poly=[[0, 0], [2, 0], [2, 2], [0, 2]], dest_area='AR1000', dest_entrance='FR1001', dest_map=TOWN)])}
icons, rows, skipped = X.build(ar)
check('jump points go to the destination arrival tiles, stable ids', rows == [(2000, 'AR1000-To1001-to-AR1001', ROOM, 200, 200), (2001, 'AR1001-To1000-to-AR1000', TOWN, 100, 100)])
ar['AR1001']['regions'][0]['anchor'] = [5, 6]
check('icon on the anchor tile when the region has one', X.build(ar)[0]['AR1001'] == [(5, 6, 2001)])
check('unconverted exit gets no icon', icons['AR1000'] == [(2, 2, 2000)] and len(skipped) == 1)

# 4. save/load: restored poll adopts a fresh module state; a stale second poll stops
game.events[:] = []
T._last_poll = 0.0; T._gen = 0; T._armed = True; T._map = TOWN; T._noted.clear()
put_party(TOWN, 112, 92)                          # loaded right in a region
game.events.append((T.poll, (7,)))                # the event restored from the save (gen 7)
run_events(3)
check('restored poll adopted (gen 7), no travel', T._gen == 7 and not game.teleports)
n0 = len(game.events)
T.start()
check('start() after adopt does not add a second poll', len(game.events) == n0)
game.events.append((T.poll, (3,)))                # an older generation poll next to the live one
run_events(2)
check('stale-generation poll stops', len(game.events) == 1)

# 5. ie_exits.collect
import ie_exits
d = tempfile.mkdtemp()
def objs(entr, regs):
    return dict(entrances=[dict(name=n, toee=[x + .5, y + .5], arrival=[x, y], orient=o) for n, x, y, o in entr],
                regions=[dict(name=n, type=t, poly=[[1, 1], [2, 2]], dest_area=a, dest_entrance=e) for n, t, a, e in regs])
json.dump(objs([('FR1001', 5, 6, 2)], [('To1001', 'travel', 'AR1001', 'FR1000'), ('To9', 'travel', 'AR1200', 'FR1000'), ('i', 'info', '', '')]),
          open(os.path.join(d, 'AR1000_objects.json'), 'w'))
json.dump(objs([('FR1000', 7, 8, 0)], [('To1000', 'travel', 'AR1000', 'FR1001')]), open(os.path.join(d, 'AR1001_objects.json'), 'w'))
got, problems = ie_exits.collect(d, {'AR1000': TOWN, 'AR1001': ROOM})
check('ie_exits: regions + entrances collected, info regions skipped', len(got['AR1000']['regions']) == 2 and got['AR1001']['entrances']['FR1000'] == [7, 8, 0])
check('ie_exits: reports the unconverted destination, flags dest_map 0',
      problems == ['AR1000 To9 -> AR1200: destination area not converted'] and got['AR1000']['regions'][1]['dest_map'] == 0 and got['AR1000']['regions'][0]['dest_map'] == ROOM)
out = os.path.join(d, 'ie_travel_data.py'); ie_exits.write(got, out)
ns = {}; exec(open(out).read(), ns)
check('ie_exits: written module imports', ns['BY_MAP'] == {TOWN: 'AR1000', ROOM: 'AR1001'})

import ie2toee
# 5b. region_anchors
kk = np.ones((10, 10, 3, 3), np.int8); kk[0:6, 0:3] = 0      # walkable strip, tiles u 0..5, v 0..2 (bbox origin 0,0)
regs = [dict(type='travel', poly=[[8, 1], [9, 1], [9, 2], [8, 2]]), dict(type='travel', poly=[[5.2, 1.5], [5.8, 1.5]]), dict(type='info', poly=[[8, 1], [9, 1]])]
an = ie2toee.region_anchors(kk, (0, 10, 0, 10), regs, (0, 0))
check('anchors: far region gets the nearest walkable tile, near region and info region none', an == {0: [5, 1]})
check('anchors: unreachable start -> none', ie2toee.region_anchors(kk, (0, 10, 0, 10), regs, (9, 9)) == {})

# 6. ie2toee.arrival_tile
import ie2toee
kind = np.ones((12, 12, 3, 3), np.int8); kind[8, 8] = 0; kind[3, 3] = 0           # bbox origin (100, 200): walkable tiles (108,208), (103,203)
bbox = (100, 112, 200, 212)
check('arrival: walkable entrance stays', ie2toee.arrival_tile(kind, bbox, 108.5, 208.5) == (108, 208, False))
check('arrival: blocked entrance moves to the nearest walkable tile within 5', ie2toee.arrival_tile(kind, bbox, 105.5, 205.5) == (103, 203, True) or
      ie2toee.arrival_tile(kind, bbox, 105.5, 205.5) == (108, 208, True))
check('arrival: nothing within 5 tiles -> unchanged, moved=None', ie2toee.arrival_tile(kind, bbox, 111.5, 200.5)[2] is None)
check('arrival: nearer one wins', ie2toee.arrival_tile(kind, bbox, 104.5, 204.5) == (103, 203, True))

# A scripted fallback must respect the same gate as the clickable world map exit.
from unittest.mock import Mock, patch
runtime = types.ModuleType('ie_runtime')
locked = dict(data.AREAS['AR1000']['regions'][0], requires_global='AR2000_Revealed', world_jump=1800)
with patch.dict(sys.modules, ie_runtime=runtime):
    runtime.get_var = lambda *args: 0
    before = list(game.teleports)
    T.travel(locked)
    check('unrevealed world route cannot teleport', game.teleports == before)
    runtime.get_var = lambda *args: 1
    T.travel(locked)
    check('revealed world route uses designated arrival', game.teleports[-1] == (ROOM, 200, 200))

    # Old sectors can predate a world exit. Rechecking must not duplicate it.
    route = dict(locked, anchor=[110, 92])
    saved_map = dict(regions=[route])
    icon = Mock()
    icon.scripts = {1: 0}
    icon.obj_get_int.return_value = 1800
    with patch.object(T, 'obj_f_scenery_teleport_to', 1, create=True), \
         patch.object(T, 'OLC_SCENERY', 2, create=True), \
         patch.object(game, 'obj_list_range', side_effect=[[], [icon]], create=True), \
         patch.object(game, 'obj_create', return_value=icon, create=True) as spawn:
        T._next_exit_check = 0
        runtime.get_var = lambda *args: 0
        T._revealed_exits(saved_map, 10)
        check('locked world exit stays hidden on a loaded save', not spawn.called)
        route.pop('requires_global')
        T._revealed_exits(saved_map, 13)
        T._revealed_exits(saved_map, 16)
        check('old sector gets one usable world exit', spawn.call_count == 1
              and icon.obj_set_int.call_args.args == (1, 1800) and icon.scripts[1] == 1099)

    old, accessible = Mock(), Mock()
    old.location = location_from_axis(427, 446)
    accessible.location = location_from_axis(429, 449)
    old.obj_get_int.return_value = accessible.obj_get_int.return_value = 2107
    moved = dict(regions=[dict(anchor=[429, 449], legacy_anchor=[427, 446], jump_id=2107)])
    with patch.multiple(T, obj_f_scenery_teleport_to=1, OLC_SCENERY=2, OF_OFF=4, create=True), \
         patch.object(game, 'obj_list_range', side_effect=[[old], [old, accessible]], create=True), \
         patch.object(game, 'obj_create', return_value=accessible, create=True) as spawn:
        T._revealed_exits(moved, 19)
        T._revealed_exits(moved, 22)
        check('old stair sector gets one accessible icon with its original jump',
              spawn.call_count == 1 and spawn.call_args.args == (2011, accessible.location)
              and accessible.obj_set_int.call_args.args == (1, 2107)
              and old.object_flag_set.call_args.args == (4,))

# A remote switch controls one native exit even when two icons share an anchor.
route = dict(locked, name='HiddenSteps', anchor=[110, 92], jump_id=2096)
route.pop('requires_global')
icon, neighbour = Mock(), Mock()
icon.obj_get_int.return_value, neighbour.obj_get_int.return_value = 2096, 2095
put_party(TOWN, 110, 92)
with patch.dict(data.AREAS['AR1000'], regions=[route]), \
     patch.multiple(T, obj_f_scenery_teleport_to=1, OLC_SCENERY=2, OF_CLICK_THROUGH=0x800, OF_DONTDRAW=0x100, create=True), \
     patch.object(game, 'obj_list_range', return_value=[neighbour, icon], create=True):
    before = list(game.teleports)
    T.set_region_active('AR1000', 'hiddensteps', 0)
    T.travel(route)
    check('closed switch disables its own exit and scripted travel', icon.object_flag_set.call_args.args == (0x900,)
          and not neighbour.object_flag_set.called and before == game.teleports)
    T.set_region_active('AR1000', 'HIDDENSTEPS', 1)
    T.travel(route)
    check('opened switch restores its exit and destination', icon.object_flag_unset.call_args.args == (0x900,)
          and not neighbour.object_flag_unset.called and len(game.teleports) == len(before) + 1)

# The Forgotten God altar tests IsOverMe, even after Entered already fired
# when the party reached the margin around the original polygon.
altar = dict(name='Quest Trigger', poly=[[0, 0], [4, 0], [4, 4], [0, 4]], module='test_altar')
module = types.SimpleNamespace(USES_IS_OVER_ME=True, BLOCKS=[])
events = []
runtime.Ctx = lambda me, other, ident, area, values: types.SimpleNamespace(events=values)
runtime.run_script = lambda context, blocks: events.append((context.region_actor, context.events))
with patch.dict(sys.modules, ie_runtime=runtime, test_altar=module), patch.object(T, '_disabled', return_value=False):
    T._triggers('AR3603', [altar], ['one', 'two'], [(4.5, 2), (8, 8)])
    T._triggers('AR3603', [altar], ['one', 'two'], [(4.5, 2), (3, 3)])
check('altar distinguishes entry margin from standing on it', events == [
    ('one', {'Entered': 'one', 'IsOverMe': []}), ('one', {'IsOverMe': ['two']})])

import ie_runtime as rt
entrant = game.party[1]
context = rt.Ctx(None, entrant, 'area_example', 'EXAMPLE', {'Entered': entrant})
context.region_actor = entrant
with patch.object(entrant, 'is_dead_or_destroyed', return_value=False, create=True):
    selected = rt.F(context, EA=2)
    check('a polygon detects the PC who entered, even when another PC leads',
          selected is entrant and rt.T.Entered(context, selected)
          and rt.T.Detect(context, selected) and context.last_trigger is entrant
          and not rt.T.Detect(context, game.leader))

# Regional picks recheck the original gates and accumulate hours across connected roads.
import ie_atlas
atlas_data = types.SimpleNamespace(LOCATIONS=dict.fromkeys(('home', 'pass', 'temple'), (0,)))
roads = {'home': {'regions': [dict(world_jump=1, dest_area='pass', travel_hours=2),
                              dict(world_jump=2, dest_area='temple', requires_global='opened', travel_hours=9)]},
         'pass': {'regions': [dict(world_jump=3, dest_area='home', travel_hours=3)]},
         'temple': {'regions': []}}
with patch.dict(sys.modules, ie_atlas_data=atlas_data, ie_runtime=runtime,
                ie_travel_data=types.SimpleNamespace(AREAS=roads)):
    runtime.get_var = lambda *args: 0
    check('locked destination absent from the atlas', 'temple' not in ie_atlas.destinations('pass'))
    runtime.get_var = lambda *args: 1
    last, hours = ie_atlas.destinations('pass')['temple']
    check('indirect route uses final entrance and sums directional hours', last['world_jump'] == 2 and hours == 12)

print('\n%d failed' % len(fails) if fails else '\nall passed')
sys.exit(1 if fails else 0)

#!/usr/bin/env python3
"""Offline tests for the IWD2 script fixes (Swift Thomas' later reveal, Phaen, spawned townsfolk):
    python3 test_scripts.py        (IWD2_DIR=<install> for the data checks; they are skipped without it)
  1. ieformats.Are: the IWD2 ARE actor 'area' script slot (0x90) and <AREA>.BCS as the default area script;
     ie_creatures.actor_scripts puts the slot right after override (GemRB order)
  2. ie_bake.start_hidden ignores the 'area' slot (the AR1200 goblins left visible and Shawford stay as they were)
  3. runtime: ChangeCurrentScript(""), HideCreature on a missing named target, IWD2 CreateCreature(res, name, pt,
     face), NearestPC, AnyPCOnMap, and source allegiance for baked and spawned creatures
  4. with the IWD2 data: the converted 1000THMV unhides Swift Thomas only after Jump_Check; 12PHASPN shows Phaen once
     AR1200.BCS has set up the battle (1200_BATTLE_SETUP, PHAEN_SPAWN_TIMER)"""
import os, sys, json, shutil, subprocess, tempfile, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'runtime')]
IE = os.environ.get('IWD2_DIR', '/workspace/iwd2-data')
HAVE_IE = any(os.path.exists(os.path.join(IE, k)) for k in ('CHITIN.KEY', 'chitin.key'))

fails = []
def check(name, cond):
    print(('PASS ' if cond else 'FAIL ') + name)
    if not cond: fails.append(name)

# ---- 1. ARE 'area' slot, script order -----------------------------------------------------------------------------
import ie_creatures
order, area = ie_creatures.actor_scripts(
    {'override': '', 'general': '10THOMF0', 'class': '', 'race': '00AFLN00', 'default': '00AMVW05',
     'specific': '00TOWNI', 'area': '1000THMV'}, {})
check('area slot right after override (GemRB SCR_AREA)', order == ['1000thmv', '00towni', '00afln00', '10thomf0', '00amvw05'])
check('area slot reported', area == '1000thmv')
order, area = ie_creatures.actor_scripts({k: '' for k in ie_creatures.SCRIPT_ORDER}, {'override': 'X', 'class': 'None'})
check('empty ARE slots: the CRE scripts', order == ['x'] and area is None)

if HAVE_IE:
    import iefs, ieformats, ie_patrol
    g = iefs.IEGame(IE)
    are = lambda a: ieformats.Are(g.read(a, 'are'))
    a1000, a1200 = are('ar1000'), are('ar1200')
    th = [x for x in a1000.actors if x['cre'].upper() == '12SWIFTH']
    check('AR1000 Swift Thomas (Hidden): area slot 1000THMV', th and th[0]['scripts'].get('area') == '1000THMV')
    ph = [x for x in a1200.actors if x['cre'].upper() == '12PHAEN']
    check('AR1200 Phaen: area slot 12PHASPN', ph and ph[0]['scripts'].get('area') == '12PHASPN')
    check('AR1200 names no area script, AR1200.BCS is the default',
          a1200.script == '' and a1200.script_or_default('AR1200', lambda n: g.exists(n, 'bcs')) == 'AR1200')
    check('AR1000 keeps its header script', a1000.script_or_default('AR1000', lambda n: True) == 'AR1000')
    patrols = ie_patrol.Survey(g).run({'AR4101', 'AR3100'})
    lysara = [r for r in patrols if r['cre'] in ('41lysara', '41lysar2', '41lysar3')]
    check('all three Lysara retreat scripts stay conditional',
          len(lysara) == 3 and all(r['bucket'] == 'conditional' for r in lysara))
    check('Ice Temple priests and Horde Fortress bugbears keep their idle patrols',
          sum(r['bucket'] == 'fixed_loop' and r['cre'] in ('41priesm', '31bugb00') for r in patrols) == 6)
else:
    print('SKIP ARE checks (no IWD2 install at %s; set IWD2_DIR)' % IE)

# ---- 2. start_hidden heuristic without the area slot ----------------------------------------------------------------
if HAVE_IE:
    import ie_bake, iecre
    tmp = tempfile.mkdtemp(prefix='test_scripts_', dir=HERE)
    try:
        json.dump({'creatures': [
            {'actor': '01_Goblin_01', 'scripts': ['12atkuhp', '00t01t', '1200atng'], 'area_script': '12atkuhp'},
            {'actor': '03_Vghotan', 'scripts': ['12atkuhp', '00t03t'], 'area_script': '00t03t'},
            {'actor': '08_Phaen', 'scripts': ['12phaspn', '00t08t', '12phaen0'], 'area_script': '12phaspn'},
            {'actor': 'Shawford_Crale', 'scripts': ['12shawf0'], 'area_script': '12shawf0'}]},
            open(os.path.join(tmp, 'AR1200_creatures.json'), 'w'))
        B = ie_bake.Baker.__new__(ie_bake.Baker)
        B.flavour = 'IWD2'
        B.a = types.SimpleNamespace(ie=IE, specs=os.path.join(tmp, 'ie_creatures_ar1200.py')); B.area = 'AR1200'
        hid = B.start_hidden()
        check('goblin with 12ATKUHP only in the area slot: not hidden by the heuristic', '01_goblin_01' not in hid)
        check('Vghotan: left to the IWD2 CRE hidden flag', '03_vghotan' not in hid and
              iecre.Cre(g.read('12vghota', 'cre'), '12vghota').start_hidden)
        check('Shawford (12SHAWF0 area slot) not hidden', 'shawford_crale' not in hid)
        check('Phaen: left to the CRE hidden flag', '08_phaen' not in hid)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    c = iecre.Cre(g.read('12phaen', 'cre'), '12phaen')
    check('12PHAEN starts hidden according to the CRE flag', c.start_hidden)

# ---- 3. runtime ---------------------------------------------------------------------------------------------------
for m in ('ie_itemrt', 'ie_bakert', 'ie_cutscene', 'ie_spellrt', 'ie_combat'):
    sys.modules[m] = None
import ie_runtime as rt
from unittest.mock import patch

def matches_race(base, subrace, ids):
    obj = types.SimpleNamespace(stat_level_get={230: base, 285: subrace}.get)
    return rt.T.Race(None, obj, ids)

with patch.object(rt, 'IN_GAME', True), patch.object(rt, 'stat_race', 230, create=True), \
        patch.object(rt, 'stat_subrace', 285, create=True):
    check('Race(HALFLING): true of a halfling and false of a half-elf',
          matches_race(6, 0, 5) and not matches_race(4, 0, 5))
    check('Race(DWARF_UNDERDARK): requires the Duergar subrace',
          matches_race(1, 3, 185) and not matches_race(1, 0, 185))

pile = rt.ScriptPile('AR4100', 'symbolcontainer', (1541, 1737))
for res in ('41AMULHS', '00RING11'):
    rt.A.GiveItemCreate(None, res, pile)
saved = rt.ie_vars.dumps()
rt.ie_vars.clear()
rt.ie_vars.loads(saved)
drops = []
fake_items = types.SimpleNamespace(make=lambda res, loc: drops.append((res, loc)) or True)
with patch.object(rt, 'ie_itemrt', fake_items), patch.object(rt, 'location_from_axis', lambda x, y: (x, y), create=True):
    pile.drop()
    pile.drop()
check('frozen soldier loot survives save/reload and releases each item once',
      sorted(drops) == [('00ring11', rt.ie_to_tile(pile.area,*pile.point)),
                        ('41amulhs', rt.ie_to_tile(pile.area,*pile.point))])
rt.ie_vars.clear()
LOG = []
rt.log = lambda msg: LOG.append(msg)
OFF, KOS = 0x10, 0x1

class Obj(object):
    def __init__(self, name, hidden=False, kos=False, factions=()):
        self.name, self.oflags, self.nflags, self.type, self.facs = name, OFF if hidden else 0, KOS if kos else 0, 14, list(factions)
        self.id = name; self.map = 5040; self.attacked = None
    def object_flags_get(self): return self.oflags
    def object_flag_set(self, f): self.oflags |= f
    def object_flag_unset(self, f): self.oflags &= ~f
    def npc_flags_get(self): return self.nflags
    def npc_flag_set(self, f): self.nflags |= f
    def npc_flag_unset(self, f): self.nflags &= ~f
    def faction_has(self, value): return value in self.factions
    def ai_stop_attacking(self): self.attacked = None
    def leader_get(self): return None
    def attack(self, o): self.attacked = o
    def turn_towards(self, o): pass
    def distance_to(self, o): return 5
    @property
    def factions(self):
        out = []
        for f in self.facs:
            if not f: break
            out.append(f)
        return tuple(out)
    def obj_set_idx_int(self, field, i, v):
        while len(self.facs) <= i: self.facs.append(0)
        self.facs[i] = v
    def __repr__(self): return self.name

class Game(object):
    party, leader = [], None
    def combat_is_active(self): return False
    def get_obj_by_id(self, k): return OBJS.get(k)

pc = Obj('pc'); Game.party = [pc]; Game.leader = pc
OBJS = {}
rt.IN_GAME, rt.game, rt.OBJ_HANDLE_NULL, rt.ONF_KOS, rt.obj_t_npc, rt.OF_OFF = True, Game(), None, KOS, 14, OFF
rt.VARS.clear()
rt.AREA_MAPS = {'AR1000': 5031, 'AR1200': 5040}
A, T = rt.A, rt.T

# The Battle Square switch reads the slot of the character who used it.
second_pc = Obj('second PC')
arena = rt.Ctx(None, pc, 'battle_square', 'AR4102')
with patch.object(Game, 'party', [pc, second_pc]):
    arena.events['Clicked'] = second_pc
    check('the Battle Square switch identifies the clicking character by party order',
          T.Clicked(arena, rt.O(arena, 'Player2'))
          and T.IsPlayerNumber(arena, rt.O(arena, 'LastTrigger'), 2)
          and not T.IsPlayerNumber(arena, rt.O(arena, 'LastTrigger'), 1)
          and not T.IsPlayerNumber(arena, second_pc, 0)
          and not T.IsPlayerNumber(arena, second_pc, 3))

referee = Obj('referee')
referee_ctx = rt.Ctx(referee, pc, 'battle_square_referee', 'AR4102')
with patch.dict(OBJS, {second_pc.id: second_pc}):
    A.SetMyTarget(referee_ctx, second_pc)
    saved = rt.ie_vars.dumps()
    rt.ie_vars.clear()
    rt.ie_vars.loads(saved)
    check('the referee remembers the reward recipient across a save',
          rt.O(referee_ctx, 'MyTarget') is second_pc and rt.O(arena, 'MyTarget') is None)
    A.SetMyTarget(referee_ctx, None)
    check('clearing MyTarget removes the saved recipient', rt.O(referee_ctx, 'MyTarget') is None)

referee.nflags |= KOS
visual_spell = types.SimpleNamespace(resref=lambda spell: 'spwi084' if spell == 2084 else None)
with patch.dict(sys.modules, {'ie_spellrt': visual_spell}):
    rt.run_script(referee_ctx, [
        (lambda c: True, [(100, [lambda c: A.ApplySpell(c, referee, 2084),
                                lambda c: A.SetGlobal(c, 'referee_ready', 'LOCALS', 1)])]),
    ])
check('the referee can initialize outside initiative despite the unmapped visual effect',
      rt.get_var(referee_ctx, 'referee_ready', 'LOCALS') == 1)

# A timed last action followed by Continue must leave the prism ready for
# the next click once the remaining script blocks have run.
console = rt.Ctx(None, pc, 'test_prism_control', 'AR4102')
queued = []
Game.timeevent_add = lambda self, *args: queued.append(args)
rt.run_script(console, [
    (lambda c: True, [(100, [lambda c: 6, rt.CONT])]),
    (lambda c: True, [(100, [lambda c: A.SetGlobal(c, 'fired', 'MYAREA', 1)])]),
])
check('Continue after a timed final action leaves the control ready',
      rt.get_var(console, 'fired', 'MYAREA') == 1 and not queued and console.ident not in rt._queues)
rt.skill_use_magic_device = 18
pc.skill_level_get = lambda skill: 7 if skill == rt.skill_use_magic_device else 0
check('numeric and named IWD2 Use Magic Device both select the native skill',
      T.CheckSkillGT(console, pc, 6, 14) and T.CheckSkillGT(console, pc, 6, 'Use_Magic_Device'))
rt.IN_GAME = False
rt.run_actions(console, [lambda c: A.ApplySpell(c, pc, 2084),
                         lambda c: A.SetGlobal(c, '4102Visited', 'MYAREA', 1)])
check('immediate ApplySpell allows the room to set its first-visit flag in the same response',
      rt.get_var(console, '4102Visited', 'MYAREA') == 1)
rt.IN_GAME = True

# A beetle disposal trigger in AR4000 uses Entered([beetle]) followed by
# ActionOverride(LastTrigger,DestroySelf). A PC crossing it must survive.
entrant = Obj('second party member')
Game.party.append(entrant)
entry = rt.Ctx(pc, None, 'area_AR4000', 'AR4000', {'Entered': entrant})
check('missing or unrelated beetle leaves the entry event untouched',
      not T.Entered(entry, None) and not T.Entered(entry, Obj('beetle')) and
      entry.events.get('Entered') == entrant)
check('Entered([PC]) remembers the actual party member', T.Entered(entry, party=True)
      and entry.last_trigger == entrant and 'Entered' not in entry.events)

region = rt.Ctx(None, pc, 'SherincalAttack', 'AR4000')
region.region_occupants = (entrant,)
check('a named party slot must be inside the region', not T.IsOverMe(region, pc)
      and T.IsOverMe(region, entrant) and region.last_trigger == entrant)
check('an unresolved regional target never matches the party', not T.IsOverMe(region, None))

clicked = rt.Ctx(None, entrant, 'console', 'AR4102', {'Clicked': entrant})
clicked.region_name = 'console'
responses = []
rt.run_script(clicked, [
    (lambda c: T.Clicked(c, pc) and False, [(100, [lambda c: responses.append('far')])]),
    (lambda c: T.Clicked(c, pc), [(100, [lambda c: responses.append(c.last_trigger)])]),
])
check('one click reaches the matching range branch and retains its operator', responses == [entrant]
      and 'Clicked' not in clicked.events)
lever = rt.Ctx(None, entrant, 'lever', 'AR4102', {'Clicked': entrant})
responses = []
rt.run_script(lever, [
    (lambda c: T.Clicked(c, pc) and False, [(100, [lambda c: responses.append('closed')])]),
    (lambda c: T.Clicked(c, pc), [(100, [lambda c: responses.append('hint'), rt.CONT])]),
    (lambda c: T.Clicked(c, pc), [(100, [lambda c: responses.append('open')])]),
])
check('a single lever click survives a failed branch and Continue', responses == ['hint', 'open']
      and 'Clicked' not in lever.events)
Game.party.remove(entrant)

# Multiple ARE rows can share Illium's script name. Only the matching tier is present.
rt.AREA_MAPS['AR4000'] = 5147
variants = [Obj('Illium tier %d' % rank) for rank in (1, 2, 3)]
placements = {}
for i, actor in enumerate(variants):
    ident = '40ilium_%d' % i
    placements[ident] = {'area_spawn': ('AR4000', 1 << i, 9, 11)}
    actor.map = 5147
    OBJS[actor.id] = actor
    rt._bound[actor.id] = (ident, 'AR4000')
rt._aliases['AR4000'] = {'illium': placements}
for rank in (1, 2, 3):
    rt.ie_vars.put('AR4000:ie2toee_spawn_difficulty', rank)
    check('Illium resolves on encounter tier %d' % rank, rt.N(region, 'Illium') is variants[rank - 1])
    check('area difficulty trigger reads tier %d' % rank, T.CheckAreaDiffLevel(rt.Ctx(None, None, '', 'AR4000'), rank))

# A door may poll its script before all named actors have bound on map load.
guard_ctx = rt.Ctx(None, None, 'AR3001_Door3', 'AR3001')
check('unresolved door guard is not dead', not T.Dead(guard_ctx, None))
check('a completed enemy selection can have no remaining target', T.Dead(guard_ctx, None, empty_matches=True))
check('missing named guard without a death variable is not dead', not T.Dead(guard_ctx, '09_HobDGu'))
rt.set_var(guard_ctx, 'SPRITE_IS_DEAD09_HobDGu', 'GLOBAL', 1)
check('the original guard death variable works without a loaded object', T.Dead(guard_ctx, '09_HobDGu'))

old_orc = rt.Ctx(None, None, '31orcold', 'AR3101')
rt._aliases['AR3101'] = {'06_bug_03': {'31bugb01_36': {'area_spawn': ('AR3101', 4, 6, 8)}}}
rt.ie_vars.put('AR3101:ie2toee_spawn_difficulty', 1)
check('Old Orc ignores the guard omitted at this encounter tier', T.Dead(old_orc, '06_Bug_03'))
check('Old Orc still requires the first guard to die', not T.Dead(old_orc, '06_Bug_01'))
check('other scripts still see an omitted guard as absent',
      not T.Dead(rt.Ctx(None, None, 'observer', 'AR3101'), '06_Bug_03'))
rt.ie_vars.put('AR3101:ie2toee_spawn_difficulty', 3)
check('a higher-tier guard must actually die', not T.Dead(old_orc, '06_Bug_03'))

def mod(name, blocks):
    m = types.ModuleType(name); m.BLOCKS = blocks; return m

# ChangeCurrentScript(""): the block fires once, later scripts run from the next round on
ran = []
m1 = mod('ie_bcs_t_drop', [(lambda c: True, [(100, [lambda c: A.ChangeCurrentScript(c, '')])])])
m2 = mod('ie_bcs_t_ai', [(lambda c: True, [(100, [lambda c: ran.append(1)])])])
rt._actor_names.setdefault('AR4000', {})['40ilium_0'] = 'Illium'
rt.tick(variants[0], '40ilium_0', 'AR4000', [m2], force=True)
check('omitted Illium cannot run its script on another tier', ran == [])
gob = Obj('gob'); OBJS['gob'] = gob
rt.tick(gob, 'gob', 'AR1200', [m1, m2], force=True)
check('ChangeCurrentScript round: later scripts wait', ran == [])
rt.tick(gob, 'gob', 'AR1200', [m1, m2], force=True)
check('ChangeCurrentScript(""): script dropped, the next one runs', ran == [1])

# HideCreature: a named target that is not there must not hide the caller (area scripts: the party leader)
c = rt.Ctx(pc, None, 'area_AR1200', 'AR1200', {})
A.HideCreature(c, rt.N(c, 'DEAD_BODY_00'), 1)
check('HideCreature(missing name) leaves the leader visible', not pc.oflags & OFF)
me = Obj('me'); A.HideCreature(rt.Ctx(me, None, 'me', 'AR1200', {}), me, 1)
check('HideCreature(Myself, TRUE) still hides', me.oflags & OFF)

# IWD2 CreateCreature(res, scriptname, point, face) / IWD CreateCreature(res, point, face)
calls = []
sys.modules['ie_spawn'] = types.SimpleNamespace(create=lambda *a: calls.append(a[1:]))
A.CreateCreature(c, '12GOBD', 'DEAD_BODY_00', (2200, 2159), 14)
A.CreateCreature(c, 'IEWOLF', (10, 20), 3)
check('IWD2 CreateCreature: name, point, face', calls[0] == ('12GOBD', (2200, 2159), 14, 'DEAD_BODY_00'))
check('IWD CreateCreature: point, face', calls[1] == ('IEWOLF', (10, 20), 3, None))

check('NearestPC -> a party member', rt.O(rt.Ctx(me, None, 'me', 'AR1200', {}), 'NearestPC') is pc)
pc.map = 5040
check('AnyPCOnMap on the party map', T.AnyPCOnMap(rt.Ctx(me, None, 'me', 'AR1200', {})))
check('AnyPCOnMap: not on another area', not T.AnyPCOnMap(rt.Ctx(me, None, 'me', 'AR1000', {})))

# The bake and the runtime share a source-based rule, including saved side changes.
import ie_allegiance as allegiance
toee = sys.modules.setdefault('toee', types.ModuleType('toee'))
toee.ONF_KOS, toee.obj_f_npc_faction = KOS, 363
reputation = types.ModuleType('ie_targos_reputation')
reputation.FACTION = 161
sys.modules['ie_targos_reputation'] = reputation
cases = [({'ea': 128, 'source_general': 1}, (9, 12)),
         ({'ea': 255, 'source_general': 1}, (9, 12)),
         ({'ea': 255, 'source_general': 2}, ()),
         ({'ea': 1, 'source_general': 1}, (9, 12)),
         ({'ea': 4, 'source_general': 5}, (34,))]
for i, (spec, template) in enumerate(cases):
    actor = Obj('faction fixture %s' % i, factions=template)
    allegiance.initialize(actor, spec)
    check('bake matches spawn for source EA %s and template %r' % (spec['ea'], template),
          actor.factions == tuple(allegiance.baked_factions(spec)))
check('exact allegiance and range filters distinguish neutral from enemy',
      allegiance.matches(128, 128) and not allegiance.matches(255, 128)
      and allegiance.matches(255, 200) and not allegiance.matches(200, 255))
citizen = Obj('new guard', factions=[9, 12, 161])
source = dict(ea=128, source_general=1)
allegiance.initialize(citizen, source)
check('clears template factions and retains an explicit guard reputation grant',
      citizen.factions == (allegiance.TOWN_FACTION, 161))
ctx = rt.Ctx(citizen, None, 'new guard', 'AR1200')
A.ChangeEnemyAlly(ctx, citizen, 255)
check('hostile transition drops the reputation faction and updates script triggers',
      citizen.factions == (allegiance.ENEMY_FACTION,) and citizen.nflags & KOS and T.Allegiance(ctx, citizen, 255))
check('hostile ChangeEnemyAlly does not order an attack', citizen.attacked is None)
saved = rt.ie_vars.dumps()
rt.ie_vars.loads(saved)
allegiance.initialize(citizen, source, existing=True)
check('persisted scripted allegiance survives reload', citizen.nflags & KOS and T.Allegiance(ctx, citizen, 255))
A.ChangeEnemyAlly(ctx, citizen, 128)
check('neutral transition clears hostility and pursuit', citizen.factions == (allegiance.TOWN_FACTION,)
      and not citizen.nflags & KOS and citizen.attacked is None and T.Allegiance(ctx, citizen, 128))
A.Enemy(ctx)
check('Enemy sets KOS without ordering an attack',
      citizen.nflags & KOS and T.Allegiance(ctx, citizen, 255) and citizen.attacked is None)
A.Attack(ctx, pc)
check('an explicit Attack still orders an attack', citizen.attacked is pc)
A.ChangeEnemyAlly(ctx, citizen, 128)
for ref in allegiance.ICE_TEMPLE_LEADERS:
    spec = dict(ea=128, source_general=5, resref=ref)
    boss = Obj(ref, factions=[allegiance.TOWN_FACTION])
    allegiance.initialize(boss, spec, existing=True)
    check('%s shares the guards faction before dialogue' % ref,
          boss.factions == tuple(allegiance.baked_factions(spec)) == (allegiance.ENEMY_FACTION,)
          and allegiance.state(boss)[0] == 128 and not boss.nflags & KOS)
    allegiance.change(boss, 255)
    allegiance.initialize(boss, spec, existing=True)
    check('%s retains hostility after dialogue and reload' % ref,
          boss.factions == (allegiance.ENEMY_FACTION,)
          and allegiance.state(boss)[0] == 255 and boss.nflags & KOS)
A.Ally(ctx)
check('scripted Ally changes faction and exact EA',
      citizen.factions == (allegiance.ALLY_FACTION,) and T.Allegiance(ctx, citizen, 4))
A.SetTeamBit(ctx, 16, 1)
A.SetTeamBit(ctx, 8, 1)
A.SetTeamBit(ctx, 16, 0)
rt.ie_vars.loads(rt.ie_vars.dumps())
check('source team flags survive reload independently of faction',
      T.IsTeamBitOn(ctx, 8) and not T.IsTeamBitOn(ctx, 16) and citizen.factions == (allegiance.ALLY_FACTION,))
old_citizen = Obj('old hostile save', kos=True, factions=(9, 12))
allegiance.initialize(old_citizen, source, existing=True)
check('legacy save retains a scripted hostile state while changing factions',
      old_citizen.factions == (allegiance.ENEMY_FACTION,) and old_citizen.nflags & KOS)
del sys.modules['ie_targos_reputation']

# talking NPC: heartbeat scripts pause for the duration of the dialogue; timers are not rewritten
barks = []
timer_vals = []
def bark(c):
    barks.append(1)
    return None
def start_timer(c):
    A.StartRandomTimer(c, 18, 3, 6)
    timer_vals.append(rt.get_var(c, '#timer18', 'LOCALS'))
    return None
hedr = Obj('hedron')
rt.OCF_MUTE = getattr(rt, 'OCF_MUTE', 0) or 0
rt.SKIP_DEFAULT = getattr(rt, 'SKIP_DEFAULT', 0) or 0
if not hasattr(pc, 'begin_dialog'):
    pc.begin_dialog = lambda npc, line: setattr(pc, 'dlg', (npc, line))
if not hasattr(hedr, 'turn_towards'):
    hedr.turn_towards = lambda o: None
if not hasattr(hedr, 'critter_flags_get'):
    hedr.critter_flags_get = lambda: 0
if not hasattr(hedr, 'object_flags_get'):
    hedr.object_flags_get = lambda: 0
m_bark = mod('ie_bcs_t_hedro', [(lambda c: not T.TimerActive(c, 18), [(100, [bark, start_timer])])])
rt.dlg_start(hedr, pc, '10hedron', 'AR1000', [(10, lambda c: True)], 10)
t0 = rt._now()
rt.tick(hedr, '10hedron', 'AR1000', [m_bark], force=True)
rt.tick(hedr, '10hedron', 'AR1000', [m_bark], force=True)
check('heartbeat scripts do not run while the NPC is in dialogue', barks == [])
check('dialog pause does not write a new timer value', timer_vals == [])
# wall/game clock still advances independently of the pause (we do not bump stored timers)
t1 = rt._now()
check('script clock still moves during dialogue (timers are not pushed)', t1 >= t0)
rt.dlg_end('10hedron')
rt.tick(hedr, '10hedron', 'AR1000', [m_bark], force=True)
check('heartbeat scripts resume after dialogue ends', barks == [1] and len(timer_vals) == 1)

# ie_bark: every FloatMessage / DisplayString* path shares one helper (dialogue-line bubble + in-dialogue skip)
floats = []
hedr.float_line = lambda *a, **k: floats.append(('line', a, k))
hedr.float_text_line = lambda *a, **k: floats.append(('text', a, k))
# no BARKS_SID / ie_strings in the offline test -> speech_bubble falls back to float_text_line
rt.dlg_start(hedr, pc, '10hedron', 'AR1000', [(10, lambda c: True)], 10)
rt.ie_bark(hedr, 8117, 'Ye lookin\' for a drink?')
rt.A.FloatMessage(type('C', (), {'me': hedr, 'area': 'AR1000'})(), hedr, 8117)
check('ie_bark and FloatMessage are silent while that NPC is in dialogue', floats == [])
other = Obj('screed')
other.float_line = lambda *a, **k: floats.append(('other', a, k))
other.float_text_line = lambda *a, **k: floats.append(('other-text', a, k))
# offline _dialog_ui_state is None (no gamedialog), so only the talking NPC is blocked; others may still bark
rt.ie_bark(other, 1, 'hey')
check('ie_bark still works for a different NPC when no dialogue UI is up', any(x[0].startswith('other') for x in floats))
rt.dlg_end('10hedron')
floats[:] = []
# a tiny ie_strings stand-in so the helper prefers the dialogue-line bubble
import types, sys
mod = types.ModuleType('ie_strings')
mod.BARKS_SID = 1499
sys.modules['ie_strings'] = mod
hedr.scripts = {1: 0}
# san_dialog may be a name; speech_bubble uses san_dialog from runtime
if not hasattr(rt, 'san_dialog'):
    rt.san_dialog = 1
    # speech_bubble refers to global san_dialog imported from toee; in tests it may be undefined.
# Call speech_bubble via ie_bark after dialogue: should attempt a bubble (line or text fallback)
rt.ie_bark(hedr, 8118, 'Come in, come in.')
check('ie_bark resumes after dialogue ends', len(floats) >= 1)

# ---- 4. converted IWD2 scripts --------------------------------------------------------------------------------------
if HAVE_IE:
    out = tempfile.mkdtemp(prefix='test_scripts_dlg_', dir=HERE)
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'ie_dialogue.py'), IE, out, '--strip-directions',
                            '--actor', '12swifth:AR1000:1551::1000thmv,10thomf0',
                            '--actor', '12phaen:AR1200:2395::12phaspn,12phaen0',
                            '--actor', '41sheri:AR4100:6339:41sheri',
                            '--area-script', 'AR1200:ar1200'], capture_output=True, text=True)
        scr = os.path.join(out, 'modules', 'ToEE', 'scr')
        check('ie_dialogue converts 1000THMV / 12PHASPN / AR1200.BCS', r.returncode == 0 and
              all(os.path.exists(os.path.join(scr, f)) for f in ('ie_bcs_1000thmv.py', 'ie_bcs_12phaspn.py', 'ie_bcs_ar1200_area.py')))
        with open(os.path.join(scr, 'py06339ie_41sheri.py'), encoding='cp1252') as f:
            sherincal_dialogue = f.read()
        check('Sherincal can still accept surrender without using it as a greeting',
              'ENTRY = None' in sherincal_dialogue and 'StartCutScene(c, "41cPriso")' in sherincal_dialogue)
        sys.path.append(scr)
        import ie_bcs_1000thmv, ie_bcs_10thomf0, ie_bcs_12phaspn, ie_bcs_12phaen0, ie_bcs_ar1200_area
        rt.VARS.clear()
        thomas = Obj('12swifth', hidden=True); OBJS['12swifth'] = thomas
        S = [ie_bcs_1000thmv, ie_bcs_10thomf0]
        rt.tick(thomas, '12swifth', 'AR1000', S, force=True)
        check('Thomas stays hidden while Jump_Check = 0', thomas.oflags & OFF)
        rt.set_var(None, 'Jump_Check', 'GLOBAL', 1)
        rt.tick(thomas, '12swifth', 'AR1000', S, force=True)
        check('1000THMV shows Thomas once Jump_Check > 0', not thomas.oflags & OFF)
        # Phaen: hidden until AR1200.BCS sets up the battle (after Goblins_Attack_Palisade) and its timer runs out
        phaen = Obj('12phaen', hidden=True); OBJS['12phaen'] = phaen
        P = [ie_bcs_12phaspn, ie_bcs_12phaen0]
        rt.tick(phaen, '12phaen', 'AR1200', P, force=True)
        check('Phaen hidden before the palisade attack', phaen.oflags & OFF)
        check('Phaen (EA neutral) turns Enemy while hidden, no attack yet', phaen.nflags & KOS and phaen.attacked is None)
        rt.set_var(None, 'Goblins_Attack_Palisade', 'GLOBAL', 1)
        area = rt.Ctx(pc, None, 'area_AR1200', 'AR1200', {})
        rt.run_script(area, ie_bcs_ar1200_area.BLOCKS)
        # (offline no goblin is bound: Dead() reads the death vars, so the teams are not dead)
        check('AR1200.BCS battle setup: 1200_BATTLE_SETUP and GOBLIN_TEAM_8_STATE set',
              rt.get_var(area, '1200_BATTLE_SETUP', 'GLOBAL') in (1, 2) and rt.get_var(area, 'GOBLIN_TEAM_8_STATE', 'MYAREA') >= 1)
        check('battle setup never hides the leader', not pc.oflags & OFF)
        rt.set_var(area, 'PHAEN_SPAWN_TIMER', 'MYAREA', 0)        # (the 5 s timer ran out)
        rt.tick(phaen, '12phaen', 'AR1200', P, force=True)
        check('12PHASPN shows Phaen after the battle setup', not phaen.oflags & OFF and
              rt.get_var(rt.Ctx(phaen, None, '12phaen', 'AR1200', {}), 'TEAM_8', 'MYAREA') == 1)
    finally:
        shutil.rmtree(out, ignore_errors=True)
else:
    print('SKIP converted-script checks (no IWD2 install)')

print('%d failed' % len(fails) if fails else 'all passed')
sys.exit(1 if fails else 0)

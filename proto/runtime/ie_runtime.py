# ie_runtime: shared Temple+ runtime for dialogue and scripts converted from Infinity Engine DLG / BCS files
# (Python 2.7, runs inside the game; also importable outside it for tests -- the toee module is optional).
#
# Generated code (see dlg2toee.py / bcs2py.py) only calls into this module:
#   T.<Trigger>(c, args...)  -> bool        triggers (Global, See, NumTimesTalkedTo, ...)
#   A.<Action>(c, args...)   -> None|wait   actions  (SetGlobal, StartDialog, GiveItem, ActionOverride, ...)
#   O(c, 'Player1'), O(c, 'NearestEnemyOf', O(c, 'Myself')), N(c, 'deathvar'), F(c, EA=255)   object references
# Unknown triggers/actions never raise: they are logged once (IE_UNSUPPORTED) and a trigger evaluates to False.
#
# Context `c` = Ctx(me, other): `me` is the object running the script ("Myself"), `other` is the dialogue partner
# (LastTalkedToBy / Protagonist fallback). Each converted object has an IE identity string (its IE script name /
# death variable) that keys LOCALS and NumTimesTalkedTo.
#
# Variables: every IE GLOBAL / LOCALS / <area> / MYAREA variable (and timer: absolute script-clock stamp) lives in the
# save-backed dict of ie_vars, keyed 'GLOBAL:name', '<AREA>:name', 'LOCALS:<ident>:name'; it is written next to every
# save and read back on load (Temple+ savehook, chained by tpModifiers/ie_varhooks.py).
import random, re
try:
    _NUM = (int, long, float)
except NameError:      # python 3 (offline tests)
    _NUM = (int, float)

try:
    from toee import *
    from utilities import location_from_axis, location_to_axis
    IN_GAME = True
except ImportError:          # unit tests / offline
    IN_GAME = False
    game = None

LOG_PATH = None              # set by the test harness; default: the Temple+ console via print
_logged = {}

def log(msg):
    line = 'IE_RT ' + msg
    if LOG_PATH:
        try:
            f = open(LOG_PATH, 'a'); f.write(line + '\n'); f.close()
        except Exception:
            pass
    try:
        print(line)
    except Exception:
        pass

def log_once(key, msg):
    if key not in _logged:
        _logged[key] = 1
        log(msg)

# ------------------------------------------------------------------------------------------------ variables
import ie_vars
import ie_allegiance
try:
    import ie_targos_reputation as targos_guard
except ImportError:
    targos_guard = None


def sync_targos_reputation():
    if targos_guard is None or not IN_GAME or not game.party:
        return
    leader = game.leader
    hostile = ie_vars.get('GLOBAL:targos_hostile') or ie_vars.get('AR1200:team_0')
    if hostile and leader.reputation_has(targos_guard.REPUTATION):
        leader.reputation_remove(targos_guard.REPUTATION)
    elif not hostile and not leader.reputation_has(targos_guard.REPUTATION):
        leader.reputation_add(targos_guard.REPUTATION)

ie_vars._log[0] = log
VARS = ie_vars.STORE     # the live dict (tests: VARS.clear())

_clk = [None, 0.0]   # [last game time seen, real time when it changed]

def _real():
    import time
    return time.time()

def _now():
    """Script clock in seconds: game time, advanced by real time while game time stands still (Temple+ keeps the
    game clock frozen outside combat/rest/travel, the IE clock always runs). Rebased whenever game time moves
    (rest, travel), so IE timers stored in it survive saves (they may run a little long after a reload)."""
    try:
        gt = game.time.time_game_in_seconds(game.time)
    except Exception:
        return _real()
    if gt != _clk[0]:
        _clk[0], _clk[1] = gt, _real()
    return gt + int(_real() - _clk[1])

def var_key(c, name, scope):
    """ie_vars key: 'GLOBAL:name', 'LOCALS:<ident>:name', '<AREA>:name' (names lower case, spaces dropped as in the IE)."""
    if not (scope or '').strip() and ':' in (name or ''):
        scope, name = name.split(':', 1)        # IE: an empty area means the name carries it ("LOCALS:CREATURE_STATE_VAR")
    s = re.sub(r'\s+', '', (scope or 'GLOBAL').upper()) or 'GLOBAL'
    n = re.sub(r'\s+', '', (name or '').lower())   # IE ignores spaces in variable names ("Apsel _Quest")
    if s == 'GLOBAL':
        return 'GLOBAL:' + n
    if s == 'LOCALS':
        return 'LOCALS:%s:%s' % ((c.ident if c is not None else '').lower(), n)
    if s == 'MYAREA':
        s = ((c.area if c is not None else '') or '').upper()
    return '%s:%s' % (s, n)

def get_var(c, name, scope):
    return ie_vars.get(var_key(c, name, scope))

def set_var(c, name, scope, value):
    k = var_key(c, name, scope)
    ie_vars.put(k, value)
    if k in ('GLOBAL:targos_hostile', 'AR1200:team_0'):
        sync_targos_reputation()
    log('SET %s = %d' % (k, int(value)))

# ------------------------------------------------------------------------------------------------ context
class Ctx(object):
    def __init__(self, me, other=None, ident='', area='', events=None, dialogue=False):
        self.dialogue = dialogue
        self.me, self.other, self.ident, self.area = me, other, ident, area
        self.events = events or {}
        self.last_trigger = None
        self.region_name = None
        self.region_occupants = ()
        self.script = None      # the BCS module being evaluated (ChangeCurrentScript)
    def __repr__(self):
        return 'Ctx(%s)' % self.ident

_bound = {}          # ToEE object id/handle -> (ident, area)
_queues = {}         # ident -> [pending action thunks]
_busy = {}           # ident -> game-seconds until which the actor is busy
_events = {}         # ident -> {event name: other object}
_placement = {}      # area -> (canvas_x, canvas_y, scale, cal_x, cal_y)
_follow_position = {}  # last tile on which each moving escort received a movement order
DIALOG_RANGE = {}

def set_placement(area, cx, cy, scale=1.0, calx=8428, caly=-4366):
    _placement[area.lower()] = (cx, cy, scale, calx, caly)

def _ie_to_tile_point(area, x, y):
    cx, cy, s, calx, caly = _placement.get(area.lower(), (0, 0, 1.0, 8428, -4366))
    X = cx + x * s; Y = cy + y * s
    a = (X - calx) / 20.0; b = (Y - caly) / 14.0
    return (b - a) / 2.0, (b + a) / 2.0

def ie_to_tile(area, x, y):
    u, v = _ie_to_tile_point(area, x, y)
    return int(round(u)), int(round(v))

def ctx_for(obj, other=None, ident=None, area=None):
    if ident is None:
        ident, area2 = _bound.get(_key(obj), ('', ''))
        area = area or area2
    return Ctx(obj, other, ident or '', area or '', _events.get(ident or '', {}))

def _key(obj):
    try:
        return obj.id
    except Exception:
        return id(obj)

def _mark_practice_target(obj, ident):
    if not IN_GAME or not ident or ident.lower().split('#', 1)[0] not in ('12kegarc', '12kegarc_ar1200', '12kegmel'):
        return
    if not obj.d20_query("Combat Practice Target"):
        obj.condition_add("IE Combat Practice Target")
        obj.npc_flag_set(ONF_NO_ATTACK)
        obj.npc_flag_unset(ONF_KOS)


def who(obj, ident, area):
    """Generated script of a runtime-spawned creature (ie_spawn: CreateCreature / INI / rest / summons) carries
    AREA = "": its instance ident and area come from the binding ie_spawn made (each copy its own ident, so copies
    keep their own script round, timers and events); after a reload (bindings are not saved) the converted ident
    and the area of the map the creature stands on."""
    _mark_practice_target(obj, ident)
    if area:
        return ident, area
    b = _bound.get(_key(obj))
    if b:
        return b
    a = ''
    try:
        m = obj.map
        for k, v in AREA_MAPS.items():
            if v == m:
                a = k.upper(); break
    except Exception:
        pass
    _bound[_key(obj)] = (ident, a)
    return ident, a

def bind(obj, ident, area):
    # Arte and Kaitlin's sole IE combat response is to escape when a PC attacks.
    # Let their scripts handle this instead of joining the mill fight as defenders.
    if IN_GAME and area == 'AR2001' and (ident or '').split('#', 1)[0] in ('20arte', '20kaitln'):
        obj.npc_flag_set(ONF_NO_ATTACK)
    _mark_practice_target(obj, ident)
    _bound[_key(obj)] = (ident, area)
    if (IN_GAME and obj and obj.type == obj_t_npc and hasattr(obj, 'proto')
            and ie_allegiance.state(obj) is None):
        import ie_spawn
        ie_spawn.migrate_saved_allegiance(obj)
    try:      # baked maps: finalize the prefab objects + attach the doors once per map load (ie_bakert)
        import ie_bakert
        ie_bakert.first_heartbeat(obj, area)
    except ImportError:
        pass

def area_spawn_allowed(spec):
    """Read the encounter size for this visit from the source ARE's party-level mask."""
    placement = spec.get('area_spawn')
    if not placement:
        return True
    area, mask, second, third = placement
    key = area + ':ie2toee_spawn_difficulty'
    rank = ie_vars.get(key)
    if not rank:
        if not game.party:
            return True
        level = sum(pc.stat_level_get(stat_level) for pc in game.party) // len(game.party)
        rank = 3 if third and level >= third else 2 if second and level >= second else 1
        ie_vars.put(key, rank)
    return bool(mask & (1 << (rank - 1)))


def _party():
    if not IN_GAME:
        return []
    try:
        return [p for p in game.party]
    except Exception:
        return []

def _pc(c):
    if c.other is not None:
        return c.other
    if IN_GAME:
        return game.leader
    return None

# ------------------------------------------------------------------------------------------------ objects
def O(c, name, inner=None):
    """object.ids reference (Myself, Player1, Protagonist, LastTalkedToBy, NearestEnemyOf(x), ...)."""
    if not isinstance(name, str):
        return name
    n = name.lower()
    base = inner if inner is not None else c.me
    if n in ('lastseenby', 'lastmarkedobject'):
        ie_vars._check()
        return ie_vars.SEEN_OBJECTS.get(_key(base))
    if n == 'mytarget':
        ie_vars._check()
        caller = str(base.id) if base else c.ident
        target = ie_vars.OBJECT_TARGETS.get(caller)
        return game.get_obj_by_id(target) if IN_GAME and target else None
    if n in ('myself',):
        return c.me
    if n in ('nothing',):
        return None
    if n == 'protagonist':
        # IWD2's CHARNAMEISGABBER rule. Player1 remains the first portrait.
        party = _party()
        if c.dialogue and c.other in party:
            return c.other
        selected = getattr(game, 'selected', ()) if IN_GAME else ()
        return next((pc for pc in party if pc in selected), party[0] if party else _pc(c))
    if n in ('player1', 'lasttalkedtoby', 'lastheardby', 'lasttrigger', 'gabber'):
        if n == 'lasttalkedtoby' or n == 'gabber':
            return _pc(c)
        if n in ('lasttrigger',) and c.last_trigger is not None:
            return c.last_trigger
        if n == 'lastheardby':
            return _pc(c)
        p = _party()
        return p[0] if p else _pc(c)
    if n.startswith('partyslot') and n[9:].isdigit():
        n = 'player' + n[9:]                 # EE PartySlotN (portrait order) = PlayerN here
    if n.startswith('player') and n[6:].isdigit():
        p = _party(); i = int(n[6:]) - 1
        return p[i] if i < len(p) else None
    if n == 'nearestpc':          # (12PHASPN: FaceObject(NearestPC) as Phaen appears)
        p = _party()
        try:
            return min(p, key=lambda o: base.distance_to(o)) if p and base is not None else (p and p[0] or None)
        except Exception:
            return p and p[0] or None
    if n in ('nearestenemyof', 'nearest', 'secondnearestenemyof'):
        return _nearest_enemy(base)
    if n in ('lastattackerof', 'lasthitter', 'lasttargetedby', 'lasthelp'):
        ev = c.events
        return ev.get('AttackedBy') or ev.get('HitBy') or ev.get('Help')
    log_once('obj:' + n, 'IE_UNSUPPORTED object %s' % name)
    return None

_aliases = {}   # area -> {ARE actor name: {converted ident: placement}}
_script_piles = {}

def _actor_placements(area, name):
    if area not in _aliases:
        m = {}
        try:
            creatures = __import__('ie_creatures_' + area.lower())
            _script_piles[area] = getattr(creatures, 'SCRIPT_PILES', {})
            for s_ in creatures.CREATURES:
                if s_.get('ident') and s_.get('actor'):
                    m.setdefault(s_['actor'].lower(), {})[s_['ident']] = s_
        except Exception:
            pass
        try:   # the baked area actors: names an ARE actor like the IE engine resolves it (from main f0052ef)
            seen = {}
            for o_ in __import__('ie_bake_' + area.lower()).OBJS.values():
                sp = o_.get('spec') or {}
                if sp.get('ident') and sp.get('actor'):
                    seen.setdefault(sp['actor'].lower(), set()).add(sp['ident'])
            for a_, ids_ in seen.items():
                if len(ids_) == 1:
                    m.setdefault(a_, {ids_.pop(): {}})
        except Exception:
            pass
        _aliases[area] = m
    return _aliases[area].get(name.lower())

_saved = {}     # ident -> saved location (SetSavedLocation), memory only

class ScriptPile(object):
    """An invisible ARE inventory anchor. Its BCS creates loot, releases it, then destroys the anchor."""
    def __init__(self, area, name, point):
        self.area, self.point = area, point
        self.key = '%s:#pile/%s/' % (area, name)

    def give(self, res):
        key = self.key + 'item/' + res.lower()
        ie_vars.put(key, ie_vars.get(key) + 1)

    def drop(self):
        prefix = self.key + 'item/'
        loc = location_from_axis(*ie_to_tile(self.area, *self.point))
        for key, count in ie_vars.items():
            if key.startswith(prefix):
                res = key[len(prefix):]
                while count:
                    if not ie_itemrt.make(res, loc):
                        raise ValueError('Could not create scripted drop ' + res)
                    count -= 1
                    ie_vars.put(key, count)
                    log('DROP_ITEM ' + res)

def N(c, name):
    """Object by IE script name / death variable (an object or None passes through: Dead(N("x")) style calls)."""
    if not isinstance(name, str):
        return name
    if IN_GAME and c and c.area:
        # ARE names identify a placement on this map. An omitted placement
        # cannot be satisfied by a binding left over from another map.
        area = re.sub('^I2(?=AR)', '', c.area.upper())
        placements = _actor_placements(area, name)
        point = _script_piles.get(area, {}).get(name.lower())
        if point:
            pile = ScriptPile(area, name.lower(), point)
            return None if ie_vars.get(pile.key + 'destroyed') else pile
        if placements:
            for key, (ident, bound_area) in _bound.items():
                if ident not in placements or (bound_area or '').upper() not in (area, 'I2' + area):
                    continue
                if not area_spawn_allowed(placements[ident]):
                    continue
                try:
                    obj = game.get_obj_by_id(key)
                    if obj and obj.map == AREA_MAPS.get(area):
                        return obj
                except Exception:
                    pass
            return None
    if IN_GAME:
        for k, (ident, area) in _bound.items():
            if (ident.lower() == name.lower() or re.sub(r'^\d+', '', ident.lower()) == name.lower()
                    or (c and area == c.area and script_name(ident, area).lower() == name.lower())):   # IWD2 10hedron = "Hedron"
                try:
                    o = game.get_obj_by_id(k)
                    if o:
                        return o
                except Exception:
                    pass
    if IN_GAME:
        try:   # a door/wall by its ARE name (OpenDoor(N("AR1200_Door4_WallNE")))
            import ie_doors
            for d, p, last in ie_doors._doors:
                if d['name'].lower() == name.lower():
                    return p
        except Exception:
            pass
    log_once('objname:' + name.lower(), 'IE_OBJ_NOT_FOUND "%s"' % name)
    return None

def F(c, **filt):
    """[EA.GENERAL.RACE...] filter; only EA (PC/ENEMY/GOODCUTOFF/EVILCUTOFF) is honoured for now."""
    ea = filt.get('EA', 0)
    if ea in (2, 30) or ea == 'PC' or ea == 'GOODCUTOFF':
        p = _party()
        return p[0] if p else None
    if ea in (255, 200) or ea == 'ENEMY' or ea == 'EVILCUTOFF':
        return _nearest_enemy(c.me, enemy_allegiance=True)
    log_once('filt:%r' % (sorted(filt.items()),), 'IE_UNSUPPORTED object filter %r' % (filt,))
    return None

def _kos(o):
    try:
        return (o.npc_flags_get() & ONF_KOS) != 0
    except Exception:
        return False

def _party_side(o):
    """True for a party member or a follower of one (the IE GOODCUTOFF side)."""
    try:
        if o in game.party:
            return True
        l = o.leader_get()
        return l is not None and l != OBJ_HANDLE_NULL and l in game.party
    except Exception:
        return False

def _who_hit_me_last(me):
    f = globals().get('obj_f_npc_who_hit_me_last')
    if f is None:
        return None
    try:
        if me.type != obj_t_npc:
            return None
        o = me.obj_get_obj(f)
        if o is None or o == OBJ_HANDLE_NULL or o == me:
            return None
        return o
    except Exception:
        return None

def _effective_ea(obj):
    if obj in game.party:
        return ie_allegiance.PC
    if _party_side(obj):
        return ie_allegiance.CONTROLLED
    stored = ie_allegiance.state(obj)
    if stored is not None:
        return stored[0]
    return ie_allegiance.ENEMY if _kos(obj) else ie_allegiance.NEUTRAL


def _hostile(me, o):
    """Scripted enemy selection follows the actors' IE sides."""
    if not me or not o:
        return False
    return {ie_allegiance.hostility(_effective_ea(me)),
            ie_allegiance.hostility(_effective_ea(o))} == {'friendly', 'hostile'}

def _nearest_enemy(me, enemy_allegiance=False):
    if not IN_GAME or me is None:
        return None
    best = None
    try:
        for o in game.obj_list_vicinity(me.location, OLC_CRITTERS):
            if o == me or _dead(o) or o.object_flags_get() & (OF_OFF | OF_DONTDRAW):
                continue
            hostile = _kos(o) if enemy_allegiance else _hostile(me, o)
            if hostile and (best is None or me.distance_to(o) < me.distance_to(best)):
                best = o
    except Exception as e:
        log_once('nearest', 'IE_ERR nearest enemy: %s' % e)
    return best

# ------------------------------------------------------------------------------------------------ triggers
class _Triggers(object):
    def __getattr__(self, name):
        def unsupported(c, *args):
            log_once('t:' + name, 'IE_UNSUPPORTED trigger %s%r -> False' % (name, args))
            return False
        return unsupported

    def True_(self, c): return True
    def InCutsceneMode(self, c):
        import ie_cutscene; return ie_cutscene.active()
    def EntirePartyOnMap(self, c): return True      # (the converted party always travels together)
    def AnyPCOnMap(self, c):
        """a party member is on the caller's area (scripts only tick while the party is on the map)."""
        if not IN_GAME:
            return True
        try:
            m = AREA_MAPS.get((c.area or '').upper())
            return m is None or game.leader.map == m
        except Exception:
            return True
    def False_(self, c): return False

    def Global(self, c, name, scope, v): return get_var(c, name, scope) == v
    def GlobalGT(self, c, name, scope, v): return get_var(c, name, scope) > v
    def GlobalLT(self, c, name, scope, v): return get_var(c, name, scope) < v
    def BitGlobal(self, c, name, scope, bits, mode=0):
        v = get_var(c, name, scope)
        # GemRB BitGlobal trigger: HandleBitMod(value, bits, mode) != 0 (BITMODE.IDS 1 AND, 2 OR, 3 XOR; 4 NAND)
        v = {2: v | bits, 3: v ^ bits, 4: v & ~bits}.get(mode, v & bits)
        return v != 0
    def GlobalTimerExpired(self, c, name, scope):
        t = get_var(c, name, scope)
        return _now() >= t           # an unset timer (0) counts as expired, like the IE
    def GlobalTimerNotExpired(self, c, name, scope):
        return not self.GlobalTimerExpired(c, name, scope)
    def TimerActive(self, c, tid): return _now() < get_var(c, '#timer%d' % tid, 'LOCALS')
    def TimerExpired(self, c, tid):
        t = get_var(c, '#timer%d' % tid, 'LOCALS')
        return t != 0 and _now() >= t

    def NumTimesTalkedTo(self, c, n): return times_talked(c) == n
    def NumTimesTalkedToGT(self, c, n): return times_talked(c) > n
    def NumTimesTalkedToLT(self, c, n): return times_talked(c) < n

    # EE TRIGGER.IDS names / extra triggers
    NumberOfTimesTalkedTo = NumTimesTalkedTo
    NumberOfTimesTalkedToGT = NumTimesTalkedToGT
    NumberOfTimesTalkedToLT = NumTimesTalkedToLT
    def ActionListEmpty(self, c): return _busy.get(c.ident, 0) <= _now() and c.ident not in _queues
    def IsCreatureAreaFlag(self, c, obj, mask):
        if obj is None:
            return False
        actor = c if obj == c.me else ctx_for(obj)
        return bool(get_var(actor, '#creature_area_flags', 'LOCALS') & mask)
    def CheckAreaDiffLevel(self, c, level):
        area = (c.area or '').upper().replace('I2AR', 'AR')
        rank = ie_vars.get(area + ':ie2toee_spawn_difficulty')
        if not rank and area:
            try:
                placements = __import__('ie_creatures_' + area.lower()).CREATURES
                for spec in placements:
                    if spec.get('area_spawn'):
                        area_spawn_allowed(spec)
                        break
            except ImportError:
                pass
            rank = ie_vars.get(area + ':ie2toee_spawn_difficulty')
        return (rank or 1) == level
    def RandomNum(self, c, rng, n): return random.randint(1, max(1, rng)) == n
    def RandomNumGT(self, c, rng, n): return random.randint(1, max(1, rng)) > n
    def RandomNumLT(self, c, rng, n): return random.randint(1, max(1, rng)) < n
    def Detect(self, c, obj): return self.See(c, obj)
    def IsGabber(self, c, obj): return obj is not None and obj == c.other
    def InParty(self, c, obj): return IN_GAME and obj is not None and obj in game.party
    def IsPlayerNumber(self, c, obj, slot):
        party = _party()
        return 1 <= slot <= len(party) and obj == party[slot - 1]
    # IWD2 dialogue triggers: the area as a number (AR1000 -> 1000), 3e skill checks, subraces (ToEE has none: False)
    def CurrentAreaIs(self, c, obj, n):
        m = AREA_MAPS.get('AR%04d' % n)
        o = obj if obj is not None else c.me
        if not IN_GAME or o is None or m is None:
            return False
        return o.map == (m[0] if isinstance(m, (tuple, list)) else m)
    def CheckSkill(self, c, obj, v, sk): return _ie_skill(obj, sk) == v
    def CheckSkillGT(self, c, obj, v, sk): return _ie_skill(obj, sk) > v
    def CheckSkillLT(self, c, obj, v, sk): return _ie_skill(obj, sk) < v
    def SubRace(self, c, obj, sr): return False
    def NumInPartyGT(self, c, n): return len(_party()) > n
    def NumInPartyLT(self, c, n): return len(_party()) < n
    def NumInParty(self, c, n): return len(_party()) == n
    def Died(self, c, obj=None): return self._event(c, 'Die')
    def InMyArea(self, c, obj):
        try:
            return obj is not None and obj.map == c.me.map
        except Exception:
            return False
    def NextTriggerObject(self, c, obj):
        log_once('nto', 'IE_PARTIAL NextTriggerObject: redirection of the next trigger not modelled')
        c.last_trigger = obj
        return True
    def Kit(self, c, obj, k):
        log_once('kit', 'IE_UNSUPPORTED trigger Kit -> False (no ToEE kits)'); return False
    def StateCheck(self, c, obj, st):
        if st & 0x800 and obj is not None:      # STATE_DEAD
            return _dead(obj)
        log_once('state:%x' % st, 'IE_UNSUPPORTED StateCheck state 0x%x -> False' % st); return False
    def OnCreation(self, c): return bool(c.events.pop('OnCreation', None))
    def AttackedBy(self, c, obj=None, style=0): return self._attacked(c, 'AttackedBy', obj)
    def HitBy(self, c, obj=None, dmg=0): return self._attacked(c, 'HitBy', obj)
    def _attacked(self, c, ev, obj):
        """AttackedBy/HitBy with the IE object filter honoured: the attacker has to be on obj's side (party vs not).
        The recorded event is not the attacker: san_start_combat records the critter itself every turn and
        san_enter_combat the critter's own target (Temple+ ai.cpp), so a townsman fighting goblins used to match
        AttackedBy([GOODCUTOFF]) and turn hostile (00T02ET/00TOWNI: TEAM_x = 1 -> Enemy()). obj_f_npc_who_hit_me_last
        (set by ProvokeHostility) names the real attacker; without one, the critter counts as attacked by obj's side
        only when that side is its enemy (a KOS goblin vs the party: as before). No filter (obj None): any attack."""
        if ev not in c.events:
            return False
        if obj is None or not IN_GAME or c.me is None:
            return self._event(c, ev)
        who = _who_hit_me_last(c.me)
        if who is None:
            w = c.events.get(ev)
            who = w if w is not None and w != c.me else None
        if who is None:
            ok = _hostile(c.me, obj)
        else:
            ok = who == obj or _party_side(who) == _party_side(obj)
        if ok:
            c.events.pop(ev, None)
            c.last_trigger = who if who is not None else obj
        return ok
    def Die(self, c): return self._event(c, 'Die')
    def Entered(self, c, obj=None, party=False):
        who = c.events.get('Entered')
        if who is None or not (who in _party() if party else obj is not None and who == obj):
            return False
        return self._event(c, 'Entered')
    def IsOverMe(self, c, obj=None, party=False):
        for occupant in c.region_occupants:
            if (party and occupant in _party()) or occupant == obj:
                c.last_trigger = occupant
                return True
        return False
    def Clicked(self, c, obj=None):
        who = c.events.get('Clicked')
        return who is not None and (who == obj or (who in _party() and obj in _party())) and self._event(c, 'Clicked')
    def CheckDoorFlags(self, c, door, mask):
        if not door or not IN_GAME or door.type != obj_t_portal or mask & ~3:
            return False
        native = door.portal_flags_get()
        flags = (1 if native & OPF_OPEN else 0) | (2 if native & OPF_LOCKED else 0)
        return flags & mask == mask
    def Opened(self, c, obj=None): return self._event(c, 'Opened')
    def Trigger(self, c, number): return c.events.get('Trigger') == number
    def Unlocked(self, c, obj=None): return self._event(c, 'Unlocked')
    def _event(self, c, ev):
        if ev in c.events:
            c.last_trigger = c.events.pop(ev)
            return True
        return False

    def Exists(self, c, obj): return obj is not None
    def HaveSpell(self, c, spell):
        if not IN_GAME:
            return False
        import ie_spellrt
        return ie_spellrt.have(c.me, spell)
    HaveSpellRES = HaveSpell
    def Dead(self, c, name, empty_matches=False):
        # Named checks use death variables and an existing corpse. An ARE actor
        # omitted by the visit's difficulty mask cannot block encounter completion.
        if isinstance(name, str):
            n = re.sub(r'\s+', '', name.lower())
            if any(get_var(c, k, 'GLOBAL') > 0 for k in ('SPRITE_IS_DEAD' + n, '_DEAD' + n, n + '_DEAD')):
                return True
            o = N(c, name)
            if o is None and IN_GAME and c and c.area:
                area = re.sub('^I2(?=AR)', '', c.area.upper())
                encounter = c.ident.lower() == 'area_' + area.lower()
                orc_guard = area == 'AR3101' and c.ident == '31orcold' and n in ('06_bug_03', '06_bug_04')
                if encounter or orc_guard:
                    placements = _actor_placements(area, name)
                    if placements and all(s.get('area_spawn') and not area_spawn_allowed(s) for s in placements.values()):
                        return True
                    # The bridge clear block lists an extra GTH05 member. The
                    # source ARE ends that group at GTH05_13 on every tier.
                    if not placements and encounter and area == 'AR2102' and n == 'gth05_14':
                        return True
            return o is not None and _dead(o)
        # The object form also succeeds when its selector resolves to no actor.
        # In particular F(c, EA=255) finds a living enemy until the area is clear.
        o = N(c, name)
        return empty_matches if o is None else _dead(o)
    def See(self, c, obj, *see_dead):
        if obj is None or (not any(see_dead) and _dead(obj)) or not self.LOS(c, obj, 0):
            return False
        if obj != c.me:
            ie_vars._check()
            ie_vars.SEEN_OBJECTS[_key(c.me)] = obj
        return True
    def LOS(self, c, obj, rng):
        if obj is None or c.me is None or not IN_GAME:
            return False
        try:
            if obj.object_flags_get() & (OF_OFF | OF_DONTDRAW):
                return False
            distance = c.me.distance_to(obj)
            # The IE can put an invisible speaker on the door's interaction
            # tile. Temple+'s visibility ray can fail when the two radii overlap.
            touching_speaker = distance <= 0 and obj in _party() and c.me.object_flags_get() & OF_OFF
            if distance < 40 and (touching_speaker or c.me.can_see(obj)):
                c.last_trigger = obj
                return True
        except Exception:
            pass
        return False
    def Range(self, c, obj, rng=None, comparison=0):
        if rng is None:
            return False
        center = getattr(c, 'region_center', None)
        if center and obj is not None:
            import ie_travel
            u, v = ie_travel._pos(obj)
            cx, cy, scale, calx, caly = _placement[c.area.lower()]
            x = ((v-u)*20 + calx-cx)/scale
            y = ((u+v)*14 + caly-cy)/scale
            distance = (int(x//16)-center[0]//16)**2 + (int(y//12)-center[1]//12)**2
            limit = (rng+1)**2
            return (distance <= limit, distance == limit, distance < limit, distance > limit,
                    distance >= limit, distance != limit)[comparison] if comparison in range(6) else False
        try:
            return c.me.distance_to(obj) <= rng / 3.0     # IE search-map units ~ 1/3 ToEE ft (rough)
        except Exception:
            return False
    def Allegiance(self, c, obj, ea):
        return obj is not None and IN_GAME and ie_allegiance.matches(_effective_ea(obj), ea)
    def IsTeamBitOn(self, c, bit):
        return c.me is not None and bool(ie_vars.get('IE_TEAM_BITS:' + str(c.me.id)) & bit)
    def HPPercentLT(self, c, obj, pct): return _hp_pct(obj) < pct
    def HPPercentGT(self, c, obj, pct): return _hp_pct(obj) > pct
    def HP(self, c, obj, hp): return _hp(obj) == hp
    def HPGT(self, c, obj, hp): return _hp(obj) > hp
    def HPLT(self, c, obj, hp): return _hp(obj) < hp
    def PartyGoldGT(self, c, n): return _party_gold() > n
    def PartyGoldLT(self, c, n): return _party_gold() < n
    def OpenState(self, c, obj, state):
        obj = N(c, obj)
        if not IN_GAME or not obj:
            return False
        if isinstance(state, str):
            flags = {'TRUE': True, 'FALSE': False, '1': True, '0': False}
            state = flags.get(state.upper())
            if state is None:
                return False
        if obj.type == obj_t_portal:
            return bool(obj.portal_flags_get() & OPF_OPEN) == bool(state)
        if obj.type == obj_t_container:
            return bool(obj.container_flags_get() & OCOF_OPEN) == bool(state)
        return False
    def TotalItemCntExclude(self, c, res, holder, count):
        if holder is None or ie_itemrt is None:
            return False
        e = ie_itemrt.entry(res)
        return len([it for it in ie_itemrt._inv(holder) if not ie_itemrt.matches(it, e)]) == count
    def TimeGT(self, c, hour): return IN_GAME and game.time.time_game_in_hours(game.time) > hour
    def TimeLT(self, c, hour): return IN_GAME and game.time.time_game_in_hours(game.time) < hour
    def ItemIsIdentified(self, c, res, obj):
        holders = (obj,) if obj is not None else _party()
        for holder in holders:
            it = item_find(holder, res)
            if it and it.obj_get_int(obj_f_item_flags) & OIF_IDENTIFIED:
                return True
        return False

    def PartyHasItem(self, c, res):
        for pc in _party():
            if item_find(pc, res):
                return True
        return False
    def NumItemsParty(self, c, res, count):
        import ie_itemrt
        return ie_itemrt.count_items(_party(), res) == count
    def NumItemsPartyGT(self, c, res, count):
        import ie_itemrt
        return ie_itemrt.count_items(_party(), res) > count
    def NumItemsPartyLT(self, c, res, count):
        import ie_itemrt
        return ie_itemrt.count_items(_party(), res) < count
    def HasItem(self, c, res, obj=None):
        o = obj if obj is not None else c.me
        return bool(item_find(o, res))
    def Gender(self, c, obj, g):
        try:   # IE gender.ids 1 MALE 2 FEMALE; ToEE stat_gender: gender_male = 1, gender_female = 0
            return {1: 1, 2: 0}.get(g, -1) == obj.stat_level_get(stat_gender)
        except Exception:
            return False
    def Race(self, c, obj, r): return _cmp_stat(c, obj, 'race', r)
    def Class(self, c, obj, k): return _cmp_stat(c, obj, 'class', k)
    def ClassEx(self, c, obj, k): return _cmp_stat(c, obj, 'class', k)
    def Alignment(self, c, obj, a): return _cmp_stat(c, obj, 'align', a)
    def CheckStat(self, c, obj, v, stat): return _ie_stat(obj, stat) == v
    def CheckStatGT(self, c, obj, v, stat): return _ie_stat(obj, stat) > v
    def CheckStatLT(self, c, obj, v, stat): return _ie_stat(obj, stat) < v
    def NearLocation(self, c, obj, x, y, rng):
        o = obj if obj is not None else c.me
        if not IN_GAME or o is None:
            return False
        u, v = ie_to_tile(c.area, x, y)
        try:
            lx, ly = location_to_axis(o.location)
        except Exception:
            return False
        # IE range is in search-map units (~16 px); a ToEE tile is ~28 px along its axes -> about rng/2 tiles
        return (lx - u) ** 2 + (ly - v) ** 2 <= (2 + rng / 2.0) ** 2
    def CreatureHidden(self, c, *target):
        # An unresolved named actor cannot be the caller's visible alternate form.
        obj = target[0] if target else c.me
        return obj is None or (IN_GAME and (obj == OBJ_HANDLE_NULL or bool(obj.object_flags_get() & OF_OFF)))
    def IsScriptName(self, c, name, obj=None):
        o = obj or c.me
        return o is not None and _bound.get(_key(o), ('',))[0].lower() in (name.lower(),) 
    def NearSavedLocation(self, c, *args):
        return True    # the saved location is the spawn point; ToEE NPCs return to their standpoint themselves

T = _Triggers()
setattr(_Triggers, 'True', lambda self, c: True)
setattr(_Triggers, 'False', lambda self, c: False)

def _dead(o):
    try:
        return o.is_dead_or_destroyed() if hasattr(o, 'is_dead_or_destroyed') else o.stat_level_get(stat_hp_current) <= -10
    except Exception:
        return True

def _hp(o):
    try:
        return o.stat_level_get(stat_hp_current)
    except Exception:
        return 0

def _hp_pct(o):
    try:
        m = o.stat_level_get(stat_hp_max)
        return 100 * o.stat_level_get(stat_hp_current) // max(1, m)
    except Exception:
        return 100

def _party_gold():
    try:
        return game.party[0].money_get() // 100     # copper -> gp
    except Exception:
        return 0

# IE -> ToEE value maps (guidance data, editable): IDS values to ToEE stats/constants
MAPS = {
    # IWD2 RACE.IDS to Temple+ base races, plus the full race ID for Duergar.
    'race': {1: 0, 2: 2, 3: 4, 4: 1, 5: 6, 6: 3, 7: 5, 185: 97},
    'class': {1: 'class_wizard', 2: 'class_fighter', 3: 'class_cleric', 4: 'class_rogue', 5: 'class_bard',
              6: 'class_paladin', 11: 'class_druid', 12: 'class_ranger', 20: 'class_sorcerer', 21: 'class_monk'},
    'stat': {34: 'stat_level', 36: 'stat_strength', 38: 'stat_intelligence', 39: 'stat_wisdom',
             40: 'stat_dexterity', 41: 'stat_constitution', 42: 'stat_charisma'},
}

def _cmp_stat(c, obj, kind, ieval):
    if obj is None or not IN_GAME:
        return False
    try:
        if kind == 'race':
            want = MAPS['race'].get(ieval)
            if want is None:
                return False
            race = obj.stat_level_get(stat_race)
            if want > 0x1F:
                race |= obj.stat_level_get(stat_subrace) << 5
            return race == want
        if kind == 'class':
            stats = CLASS_LEVELS.get(ieval, ())
            return bool(stats) and all(obj.stat_level_get(globals()[stat]) > 0 for stat in stats)
        if kind == 'align':
            a = obj.critter_get_alignment()
            return _align_match(ieval, a)
    except Exception as e:
        log_once('cmp:' + kind, 'IE_ERR %s: %s' % (kind, e))
    return False

def _align_match(ieval, toee):
    # IE alignmen.ids: 0xLG (L: 1 lawful 2 neutral 3 chaotic, G: 1 good 2 neutral 3 evil), 0x01..0x03 / 0x10.. masks
    # ToEE: ALIGNMENT_LAWFUL=1 CHAOTIC=2 GOOD=4 EVIL=8 (neutral = 0 bits)
    lc = (toee & 1) and 1 or ((toee & 2) and 3 or 2)
    ge = (toee & 4) and 1 or ((toee & 8) and 3 or 2)
    hi, lo = (ieval >> 4) & 0xF, ieval & 0xF
    if hi and lo:
        return hi == lc and lo == ge
    if hi:
        return hi == lc
    if lo:
        return lo == ge
    return True

_IWD2_SKILLS = ('alchemy', 'animal_empathy', 'bluff', 'concentration', 'diplomacy',
                'disable_device', 'hide', 'intimidate', 'knowledge_arcana', 'move_silently',
                'open_lock', 'pick_pocket', 'search', 'spellcraft', 'use_magic_device',
                'wilderness_lore')

def _ie_skill(obj, sk):
    """IWD2 SKILLS.IDS name -> the ToEE skill rank (unknown skills: 0, logged)"""
    if obj is None or not IN_GAME:
        return 0
    # Compiled BCS passes SKILLS.IDS indices. Dialogue source can pass names.
    if isinstance(sk, int) and 0 <= sk < len(_IWD2_SKILLS):
        sk = _IWD2_SKILLS[sk]
    n = 'skill_' + re.sub(r'[^a-z]+', '_', str(sk).lower()).strip('_')
    n = {'skill_alchemy': 'skill_craft', 'skill_wilderness_lore': 'skill_wilderness_lore', 'skill_animal_empathy': 'skill_handle_animal'}.get(n, n)
    if n not in globals():
        log_once('skill:%s' % sk, 'IE_UNSUPPORTED skill %s' % sk)
        return 0
    return obj.skill_level_get(globals()[n])

def _ie_stat(obj, stat):
    n = MAPS['stat'].get(stat)
    if n is None or obj is None or not IN_GAME:
        log_once('stat:%s' % stat, 'IE_UNSUPPORTED stat %s' % stat)
        return 0
    return obj.stat_level_get(globals()[n])

# items: IE resref -> converted item (ie_itemrt + the generated ie_itemmap; docs/items.md). Unknown items are logged.
try:
    import ie_itemrt
except ImportError:
    ie_itemrt = None

def item_proto(res):
    if ie_itemrt is None:
        log_once('item:' + res.lower(), 'IE_ITEM_UNMAPPED %s' % res)
        return None
    return ie_itemrt.proto(res)

def item_find(holder, res):
    if ie_itemrt is None or holder is None:
        return None
    return ie_itemrt.find(holder, res)

def item_give(res, holder):
    if ie_itemrt is None or holder is None:
        return None
    return ie_itemrt.give(res, holder)

# ------------------------------------------------------------------------------------------------ dialogue
def times_talked(c):
    return get_var(c, '#talked', 'LOCALS')

def _hide_dialogue_speaker(npc, added_flags):
    try:
        import gamedialog
        if gamedialog.is_engaged():
            game.timeevent_add(_hide_dialogue_speaker, (npc, added_flags), 300, 1)
        elif npc and not npc.is_dead_or_destroyed():
            npc.object_flag_set(OF_OFF)
            if added_flags:
                npc.object_flag_unset(added_flags)
    except RuntimeError:
        pass  # the speaker's map unloaded

# ident -> {'npc', 'seen_ui'}. Heartbeat scripts of a creature in dialogue are paused (tick),
# the same way they already pause in a cutscene. Timers are not touched.
_DIALOG = {}

def _dialog_ui_state():
    """True/False when Temple+'s gamedialog reports the modal dialogue UI; None if the module is absent."""
    try:
        import gamedialog
        return bool(gamedialog.is_engaged())
    except Exception:
        return None

def dlg_end(ident=None, *args, **kwargs):
    """Dialogue-exit hook: heartbeat scripts may run again. Safe to call more than once. Returns 1 so it can
    be used as a ToEE reply effect."""
    if ident is None:
        _DIALOG.clear()
    else:
        _DIALOG.pop(ident, None)
    return 1

def _pause_scripts_for_dialog(obj, ident):
    rec = _DIALOG.get(ident)
    if rec is None:
        return False
    ui = _dialog_ui_state()
    if ui is True:
        rec['seen_ui'] = True
        return True
    if ui is False and rec.get('seen_ui'):
        dlg_end(ident)
        return False
    # UI not up yet (begin_dialog is queued 1ms) or unknown (offline tests): keep paused until dlg_end.
    return True

def dlg_start(npc, pc, ident, area, states, entry):
    """Called from the generated san_dialog. `states` = [(state_line, cond_fn)] in IE evaluation order (state
    trigger table order); the first whose condition holds is the entry line. NumTimesTalkedTo counts up after."""
    ident, area = who(npc, ident, area)
    c = Ctx(npc, pc, ident, area, dialogue=True)
    bind(npc, ident, area)
    line = None
    for ln, cond in states:
        try:
            ok = cond(c)
        except Exception as e:
            log('IE_ERR state %d condition: %s' % (ln, e)); ok = False
        if ok:
            line = ln; break
    if line is None:
        line = entry
    if line is None:
        log('DLG %s: no valid start state' % ident)
        try:
            npc.float_text_line('...', 1)
        except Exception:
            pass
        return SKIP_DEFAULT if IN_GAME else None
    # Some stock monster prototypes (including the bugbear captain) are mute.
    # A converted IE dialogue with a valid line explicitly gives this NPC speech.
    # Clear the prototype flag on the instance. D20 silence effects still apply.
    if IN_GAME and npc.critter_flags_get() & OCF_MUTE:
        npc.critter_flag_unset(OCF_MUTE)
    set_var(c, '#talked', 'LOCALS', times_talked(c) + 1)
    log('DLG %s start line %d (talked %d)' % (ident, line, times_talked(c) - 1))
    try:
        npc.turn_towards(pc)
    except Exception:
        pass
    if IN_GAME and ident in DIALOG_RANGE and npc.object_flags_get() & OF_OFF:
        # IE can speak through a hidden creature. Temple+'s queued dialogue
        # needs an active handle; keep the speaker invisible and unpickable.
        flags = OF_DONTDRAW | OF_CLICK_THROUGH | OF_NO_BLOCK
        added = flags & ~npc.object_flags_get()
        npc.object_flag_set(flags)
        npc.object_flag_unset(OF_OFF)
        game.timeevent_add(_hide_dialogue_speaker, (npc, added), 500, 1)
    _DIALOG[ident] = {'npc': npc, 'seen_ui': False}
    pc.begin_dialog(npc, line)
    return SKIP_DEFAULT if IN_GAME else None

def dlg_cond(npc, pc, ident, area, fn):
    ident, area = who(npc, ident, area)
    try:
        return bool(fn(Ctx(npc, pc, ident, area, dialogue=True)))
    except Exception as e:
        log('IE_ERR dialog condition %s: %s' % (ident, e))
        return False

def dlg_do(npc, pc, ident, area, actions, journal=None, end=False):
    """Dialogue transition effect: run the IE actions (queued on the NPC, like the IE) and note journal text."""
    ident, area = who(npc, ident, area)
    c = Ctx(npc, pc, ident, area, dialogue=True)
    if journal is not None:
        journal_add(journal[0], journal[1]) if isinstance(journal, tuple) else log('JOURNAL %s' % journal)
    run_actions(c, actions)
    if end:
        dlg_end(ident)
    return 1

# ------------------------------------------------------------------------------------------------ actions
CONTINUE = object()

def run_actions(c, actions):
    """Execute a response's actions in order. An action may return a delay (game seconds) -> the rest are
    scheduled after it (IE action queue semantics, simplified)."""
    q = list(actions)
    _run_q(c, q)

def _run_q(c, q):
    while q:
        fn = q.pop(0)
        try:
            r = fn(c)
        except Exception as e:
            log('IE_ERR action in %s: %s' % (c.ident, e)); r = None
        if r is CONTINUE or r is None:
            continue
        if isinstance(r, _NUM) and r > 0:
            if MODE['round']:          # a combat round plans one action; IE waits do not carry into later rounds
                continue
            _busy[c.ident] = _now() + r
            if q and IN_GAME:
                game.timeevent_add(_resume, (c.me, c.other, c.ident, c.area, len(q)), int(r * 1000), 1)
                _queues[c.ident] = (c, q)
            return
    _busy.pop(c.ident, None)

def _resume(me, other, ident, area, n):
    ent = _queues.pop(ident, None)
    if ent:
        _run_q(ent[0], ent[1])
    return 1

MODE = {'round': False, 'dry': False, 'probe': False, 'fail': []}
# actions that are checked for feasibility in a combat round; every other action is a no-op during the dry run
COMBAT_ACTIONS = set(['Spell', 'SpellNoDec', 'ForceSpell', 'ForceSpellRange', 'ReallyForceSpell', 'ReallyForceSpellDead',
                      'ApplySpell', 'SpellPoint', 'SpellPointNoDec', 'ForceSpellPoint', 'ForceSpellPointRange',
                      'ReallyForceSpellPoint', 'SpellRES', 'ForceSpellRES', 'ReallyForceSpellRES', 'ApplySpellRES',
                      'Attack', 'AttackOneRound', 'AttackReevaluate'])

def _noop(*args):
    return None

_MISSING = object()     # an action argument that was not given (vs. an object reference that resolved to None)

class _Actions(object):
    def __getattribute__(self, name):
        if MODE['dry'] and name[:1] != '_' and name not in COMBAT_ACTIONS:
            return _noop
        return object.__getattribute__(self, name)

    def __getattr__(self, name):
        def unsupported(c, *args):
            log_once('a:' + name, 'IE_UNSUPPORTED action %s%r' % (name, args))
        return unsupported

    def Continue(self, c): return CONTINUE
    def NoAction(self, c): return None
    def SetMyTarget(self, c, target):
        if IN_GAME:
            ie_vars._check()
            caller = str(c.me.id) if c.me else c.ident
            if target:
                ie_vars.OBJECT_TARGETS[caller] = str(target.id)
            else:
                ie_vars.OBJECT_TARGETS.pop(caller, None)
    def Kill(self, c, target):
        if IN_GAME and target and not _dead(target):
            target.critter_kill_by_effect()
    def MultiPlayerSync(self, c): return None
    def SetGlobal(self, c, name, scope, v): set_var(c, name, scope, v)
    def TriggerActivation(self, c, region, state):
        if isinstance(region, str) and c.area:
            # Zero means no override. Keep explicit off and on distinct across saves.
            if isinstance(state, str):
                state = state.upper() not in ('FALSE', '0')
            set_var(c, '__ie_region_active_' + region, c.area.upper().replace('I2AR','AR'), 1 if state else -1)
    def IncrementGlobal(self, c, name, scope, v): set_var(c, name, scope, get_var(c, name, scope) + v)
    def SetCreatureAreaFlag(self, c, obj, mask, enabled):
        if obj is not None:
            actor = c if obj == c.me else ctx_for(obj)
            flags = get_var(actor, '#creature_area_flags', 'LOCALS')
            set_var(actor, '#creature_area_flags', 'LOCALS', flags | mask if enabled else flags & ~mask)
            if IN_GAME and mask & 0x20000:  # IWD2 MC_INVULNERABLE
                (obj.object_flag_set if enabled else obj.object_flag_unset)(OF_INVULNERABLE)
    def SetDoorFlag(self, c, door, mask, enabled):
        if IN_GAME and door and door.type == obj_t_portal and mask & 8192:
            # IWD2 DOOR_HIDDEN leaves the physical door and its state in place.
            (door.object_flag_set if enabled else door.object_flag_unset)(OF_CLICK_THROUGH)
    def BitGlobal(self, c, name, scope, bits, mode):
        v = get_var(c, name, scope)
        v = {0: bits, 1: v & bits, 2: v | bits, 3: v ^ bits, 4: v & ~bits}.get(mode, v)   # GemRB BM_SET/AND/OR/XOR/NAND (BITMODE.IDS 1-3)
        set_var(c, name, scope, v)
    def SetGlobalTimer(self, c, name, scope, secs): set_var(c, name, scope, _now() + secs)
    def StartTimer(self, c, tid, secs): set_var(c, '#timer%d' % tid, 'LOCALS', _now() + secs)
    def StartRandomTimer(self, c, tid, lo, hi): set_var(c, '#timer%d' % tid, 'LOCALS', _now() + random.randint(lo, max(lo, hi)))
    def SetNumTimesTalkedTo(self, c, n): set_var(c, '#talked', 'LOCALS', n)
    def Wait(self, c, secs): return secs
    def SmallWait(self, c, ticks): return max(1, ticks // 15)
    def AdvanceTime(self, c, seconds):
        # An IE hour takes 300 script seconds. Temple+ takes calendar milliseconds.
        if IN_GAME and seconds > 0:
            remaining = seconds * 12000
            while remaining:
                delta = min(remaining, 2147483647)
                game.gametime_add(delta)
                remaining -= delta
    def SetDialogueRange(self, c, r): DIALOG_RANGE[c.ident] = r
    def ClearAllActions(self, c):
        _queues.pop(c.ident, None); _busy.pop(c.ident, None)

    def ActionOverride(self, c, obj, action):
        if obj is None:
            log('IE_OBJ_NOT_FOUND ActionOverride target'); return None
        ident, area = _bound.get(_key(obj), (c.ident + '>', c.area))
        c2 = Ctx(obj, c.other, ident, area, _events.get(ident, {}))
        run_actions(c2, [action])

    def Dialog(self, c, obj): return self.StartDialog(c, None, obj)
    def StartDialogNoSet(self, c, obj): return self.StartDialog(c, None, obj)
    def StartDialog(self, c, dlg, obj):
        if obj is None or not IN_GAME:
            return
        try:
            import ie_cutscene
        except ImportError:     # standalone dialogue conversions have no area/cutscene runtime
            pass
        else:
            ie_cutscene.handoff_to_dialogue()
        log('DIALOG %s -> %s' % (c.ident, obj))
        try:
            c.me.turn_towards(obj); obj.turn_towards(c.me)      # Co8 style: face each other, then talk
        except Exception:
            pass
        try:
            if obj in game.party:
                c.me.object_script_execute(obj, san_dialog)    # same path as the player clicking the NPC
            else:
                obj.object_script_execute(c.me, san_dialog)
        except Exception as e:
            log('IE_ERR StartDialog: %s' % e)
    def StartStore(self, c, store, obj):
        log('STORE %s' % store)
        try:
            if ie_itemrt is not None and ie_itemrt.STORES.has_key(store.lower()):
                ie_itemrt.open_store(store, c.me, obj or _pc(c))
            else:
                (obj or _pc(c)).barter(c.me)
        except Exception as e:
            log('IE_ERR StartStore: %s' % e)
    def Enemy(self, c, ea=ie_allegiance.ENEMY):
        log('ENEMY %s' % c.ident)
        if IN_GAME and c.me is not None:
            try:
                ie_allegiance.change(c.me, ea)
            except Exception as e:
                log('IE_ERR Enemy: %s' % e)
    def Attack(self, c, obj):
        if MODE.get('probe'):
            MODE['fail'].append('Attack'); return None
        r = _round_for(c)
        if r is not None:                      # combat round: feasibility check / plan, executed by Temple+ AI
            if MODE['dry']:
                code, p = r.check_attack(obj)
                if code:
                    MODE['fail'].append('Attack: %s' % _reason(code))
            else:
                r.plan_attack(obj)
            return None
        if IN_GAME and obj is not None:
            c.me.attack(obj)
    def AttackOneRound(self, c, obj): self.Attack(c, obj); return 6
    def EscapeArea(self, c):
        log('ESCAPE %s' % c.ident)
        if IN_GAME and c.me is not None:
            try:
                c.me.runoff(c.me.location - 3)
            except Exception:
                pass
            game.timeevent_add(_destroy, (c.me,), 2500, 1)
    def EscapeAreaDestroy(self, c, delay=0): self.EscapeArea(c)
    def DestroySelf(self, c):
        log('DESTROY %s' % c.ident)
        if isinstance(c.me, ScriptPile):
            ie_vars.put(c.me.key + 'destroyed', 1)
            return
        if IN_GAME and c.me is not None:
            _destroy_with_inventory(c.me)
    def AddXPVar(self, c, name, strref):
        xp = XP2DA.get(name.strip().upper())
        if xp is None:
            log_once('xp:' + name, 'IE_XP unknown EXPTABLE entry ' + name)
            return
        self.AddexperienceParty(c, xp)
    AddXpVar = AddXPVar
    def AddExperiencePartyCR(self, c, cr):
        living = [pc for pc in _party() if not _dead(pc)]
        if living and CHALLENGE_XP:
            level = sum(pc.stat_level_get(stat_level) for pc in living) // len(living)
            row = CHALLENGE_XP[min(max(1, level), len(CHALLENGE_XP)) - 1]
            # IWD2 indexes the table by CR from its first (fractional) column
            # and halves the result before dividing it among the living party.
            award = row[min(max(1, cr), len(row)) - 1] // 2 // len(living)
            for pc in living:
                pc.award_experience(award)
            log('XP CR %d level %d: %d each' % (cr, level, award))
    def AddexperienceParty(self, c, xp):
        log('XP party %d' % xp)
        for pc in _party():
            try:
                pc.award_experience(xp // max(1, len(_party())))
            except Exception:
                pass
    def GiveItem(self, c, res, obj):
        if obj is not None and IN_GAME:
            it = item_find(c.me, res)
            if it:
                obj.item_get(it)
            else:
                item_give(res, obj)
        log('GIVE %s -> %s' % (res, obj is not None and 'target' or 'none'))
    def TransferInventory(self, c, source, target):
        if IN_GAME and source and target and source != target:
            items = {item.id: item for item in ie_itemrt._inv(source)}
            for item in items.values():
                ie_itemrt.transfer(target, item)
    def DropInventoryEX(self, c, obj):
        if isinstance(obj, ScriptPile):
            obj.drop()
        elif obj is not None:
            log_once('dropinventoryex', 'IE_UNSUPPORTED DropInventoryEX on a physical inventory')
    def GiveItemCreate(self, c, res, obj, a=0, b=0, d=0):
        if isinstance(obj, ScriptPile):
            obj.give(res)
        elif not IN_GAME or obj is None or not item_give(res, obj):
            return
        log('CREATE_ITEM %s' % res)
    def Lock(self, c, obj):
        if IN_GAME and obj:
            if obj.type == obj_t_container:
                obj.container_flag_set(OCOF_LOCKED)
            elif obj.type == obj_t_portal:
                obj.portal_flag_set(OPF_LOCKED)
    def TakePartyItem(self, c, res):
        log('TAKE %s' % res)
        if IN_GAME:
            for pc in _party():
                it = item_find(pc, res)
                if it:
                    if c.me and c.me.type in (obj_t_pc, obj_t_npc, obj_t_container):
                        if c.me != pc:
                            ie_itemrt.transfer(c.me, it)
                    else:
                        it.destroy()
                    return
    def TakePartyItemNum(self, c, res, count):
        if not IN_GAME or c.me is None:
            return
        for pc in _party():
            while count > 0:
                item = item_find(pc, res)
                if not item:
                    break
                field = None
                if item.type == obj_t_ammo:
                    field = obj_f_ammo_quantity
                elif item.type == obj_t_money:
                    field = obj_f_money_quantity
                quantity = max(1, item.obj_get_int(field)) if field is not None else 1
                if quantity > count:
                    part = ie_itemrt.give(res, c.me, count)
                    if part:
                        item.obj_set_int(field, quantity - count)
                    return
                c.me.item_get(item)
                if item_find(pc, res) == item:
                    return
                count -= quantity
    def DestroyItem(self, c, res):
        item = item_find(c.me, res) if IN_GAME and c.me is not None else None
        if item:
            item.destroy()
    def TakePartyGold(self, c, gp):
        log('TAKE_GOLD %d' % gp)
        if IN_GAME:
            game.party[0].money_adj(-gp * 100)
    def GiveGoldForce(self, c, gp):
        if IN_GAME:
            game.party[0].money_adj(gp * 100)
    def FloatMessage(self, c, obj, strref): return self.DisplayStringHead(c, obj, strref)
    def DisplayString(self, c, obj, strref): return self.DisplayStringHead(c, obj, strref)
    def DisplayMessage(self, c, strref):
        msg = text(strref)
        log('MESSAGE %s' % msg)
        if IN_GAME:
            game.create_history_freeform(msg + '\n\n')
            if game.leader:
                game.leader.float_text_line(msg, 0)
    def DisplayStringHead(self, c, obj, strref):
        txt = text(strref)
        log('FLOAT %s' % txt)
        if IN_GAME and (obj or c.me) is not None:
            ie_bark(obj or c.me, strref, txt)
    def Face(self, c, d):
        # IE orientation: 16 steps, 0 = south (screen down), clockwise: 4 = west, 8 = north, 12 = east
        if IN_GAME and c.me is not None:
            import math
            th = d * math.pi / 8.0; dx, dy = -math.sin(th), math.cos(th)
            du = (dy / 14.0 - dx / 20.0) / 2.0 * 60; dv = (dy / 14.0 + dx / 20.0) / 2.0 * 60
            try:
                u, v = location_to_axis(c.me.location)
                c.me.turn_towards_loc(location_from_axis(int(round(u + du)), int(round(v + dv))))
            except Exception as e:
                log('IE_ERR Face: %s' % e)
    def FaceObject(self, c, obj):
        if IN_GAME and obj is not None:
            c.me.turn_towards(obj)
    def MoveToPoint(self, c, pt):
        u, v = ie_to_tile(c.area, pt[0], pt[1])
        log('MOVE %s -> IE(%d,%d) tile(%d,%d)' % (c.ident, pt[0], pt[1], u, v))
        if IN_GAME and c.me is not None and _on_waypoints(c.me):
            return 3      # a baked fixed-loop patrol: the engine walks the converted waypoints (ie_patrol.py)
        if IN_GAME and c.me is not None:
            try:
                if (getattr(c.script, 'RESREF', '').lower() == '41parena' and tuple(pt) == (1792, 2494)):
                    # The oversized referee can fail to path to the board's
                    # staging point. His next round already uses this jump.
                    import debug
                    if not debug.pathto(c.me, u, v):
                        self.JumpToPoint(c, pt)
                        return None
                _walk(c.me, u, v)
            except Exception as e:
                log('IE_ERR MoveToPoint: %s' % e)
        return 3
    def MoveToObject(self, c, obj):
        if IN_GAME and obj is not None:
            try:
                c.me.run_to(obj.location)
            except Exception:
                pass
        return 2
    def MoveToObjectFollow(self, c, obj):
        if IN_GAME and c.me is not None and obj is not None and c.me.distance_to(obj) > 5:
            import debug
            x, y = location_to_axis(obj.location)
            sx, sy = location_to_axis(c.me.location)
            # A party member occupies their own tile. Aim for reachable ground
            # beside them, including when the rest of the party crowds a door.
            nearby = [(x+dx,y+dy) for dx in range(-2,3) for dy in range(-2,3) if dx or dy]
            nearby.sort(key=lambda p: ((p[0]-x)**2+(p[1]-y)**2, (p[0]-sx)**2+(p[1]-sy)**2))
            point = next((p for p in nearby if p != (sx,sy) and debug.pathto(c.me,*p)), None)
            if point is None:
                return 2
            dest = location_from_axis(*point)
            for standpoint in (STANDPOINT_DAY, STANDPOINT_NIGHT):
                c.me.standpoint_set(standpoint, -1, dest, obj.map, 0.0, 0.0)
            key = _key(c.me)
            previous = _follow_position.get(key)
            _follow_position[key] = (sx, sy)
            if previous == (sx, sy) and not c.me.is_performing():
                try:
                    c.me.action_perform(D20A_UNSPECIFIED_MOVE, OBJ_HANDLE_NULL, dest)
                    return 2
                except RuntimeError:
                    pass
            c.me.run_to(dest)
        return 2
    def SetInterrupt(self, c, flag): return None
    def ChangeCurrentScript(self, c, res):
        """Replace the script being evaluated for this actor; "" removes it (12ATKHID / 12ATKUHP / 12SHAWF0 drop themselves
        once done). Left as a no-op the block fired every round and, having no Continue(), kept the actor's later
        scripts (combat AI) from ever running."""
        if not res and getattr(c, 'door_script_key', None):
            ie_vars.put(c.door_script_key, 1)
            return
        cur = getattr(c, 'script', None)
        if cur is None:
            return None
        rep_ = None
        if res:
            try:
                rep_ = __import__('ie_bcs_%s' % res.lower())
            except ImportError:
                log_once('ccs:' + res.lower(), 'IE_UNSUPPORTED ChangeCurrentScript(%s): not converted, script dropped' % res)
        _swapped[(c.ident, cur.__name__)] = rep_
        log('CHANGE_SCRIPT %s %s -> %s' % (c.ident, cur.__name__, rep_ and rep_.__name__ or '(none)'))
    def CreateCreature(self, c, cre, *rest):
        # IWD/BG CreateCreature(S:NewObject, P:Location, I:Face); IWD2 adds S:ScriptName before the point
        # (AR1200.BCS: CreateCreature("12GOBD", "DEAD_BODY_00", [2200.2159], 14), later HideCreature("DEAD_BODY_00"))
        rest = list(rest)
        name = rest.pop(0) if rest and isinstance(rest[0], str) else ''
        pt = rest[0] if rest else (-1, -1)
        face = rest[1] if len(rest) > 1 else 0
        import ie_spawn; ie_spawn.create(c, cre, pt, face, name or None)
    CreateCreatureImpassable = CreateCreature
    def CreateCreatureObject(self, c, cre, obj, *rest):
        import ie_spawn; ie_spawn.create(Ctx(obj or c.me, c.other, c.ident, c.area, c.events), cre, (-1, -1), 0)
    CreateCreatureObjectOffscreen = CreateCreatureObject
    def CreateCreatureObjectOffset(self, c, cre, obj, pt=(0, 0)):
        import ie_spawn; ie_spawn.create(Ctx(obj or c.me, c.other, c.ident, c.area, c.events), cre, (-1, -1), 0)
    def SetHomeLocation(self, c, pt): return None
    def MoveToSavedLocationn(self, c, name, scope): return None
    MoveToSavedLocation = MoveToSavedLocationn
    def AttackReevaluate(self, c, obj, ticks): self.Attack(c, obj); return max(1, ticks // 15)
    def DisplayStringNoNameDlg(self, c, obj, strref): return self.DisplayStringHead(c, obj, strref)
    DisplayStringNoName = DisplayStringNoNameDlg
    def AddJournalEntry(self, c, strref, kind=0):
        k = str(kind).upper()
        journal_add(strref, 'done' if 'DONE' in k or k == '2' else 'info' if 'INFO' in k or k == '4' else 'quest')
    def EraseJournalEntry(self, c, strref): journal_add(strref, 'erase')
    def SetQuestDone(self, c, strref): journal_add(strref, 'done')
    def AddXP2DA(self, c, row):
        xp = XP2DA.get(row.upper())
        log('XP2DA %s -> %s' % (row, xp))
        if xp:
            self.AddexperienceParty(c, xp)
    def RevealAreaOnMap(self, c, area): log('REVEAL %s' % area)
    def StartMovie(self, c, res):
        log('MOVIE %s' % res)
        if IN_GAME:
            import ie_movies_rt
            ie_movies_rt.play(res.lower())
    def IncrementChapter(self, c, res=''):
        """IE chapter break: CHAPTER += 1 and the chapter screen -> the converted ToEE slide (ie_movies.py).
        IWD names the text ("CHPTXT<n>"); IWD2 passes "" and shows CHAPTERS.2DA row <new CHAPTER> (new games start at -1: prologue first)."""
        old = get_var(c, 'CHAPTER', 'GLOBAL')
        set_var(c, 'CHAPTER', 'GLOBAL', old + 1)
        m = re.match(r'chptxt(\d+)$', (res or '').lower())
        n = int(m.group(1)) if m else old + 1     # IWD2: CHAPTER starts at -1, the first call -> 0 = prologue
        log('CHAPTER %d -> slide %d' % (old + 1, n))
        if IN_GAME:
            import ie_movies_rt
            ie_movies_rt.play('chapter%d' % n)
    def TextScreen(self, c, res):
        m = re.match(r'chptxt(\d+)$', (res or '').lower())
        if m and IN_GAME:
            import ie_movies_rt
            ie_movies_rt.play('chapter%s' % m.group(1))
    def ReturnToSavedLocation(self, c): return None
    def LeaveAreaLUA(self, c, area, parchment, pt, face=0):
        m = AREA_MAPS.get(area.upper())
        log('LEAVE_AREA %s -> map %s' % (area, m))
        if m and IN_GAME:
            # IE queues one departure per portrait in parallel. Temple+ moves
            # the whole party on the first one, including at Oswald's takeoff.
            transfers = getattr(c, 'party_transfers', None)
            if transfers is not None and m in transfers:
                return
            u, v = ie_to_tile(area, pt[0], pt[1])
            game.fade_and_teleport(0, 0, 0, m, u, v)
            if transfers is not None:
                transfers.add(m)
    LeaveArea = LeaveAreaLUA
    def StartCutSceneMode(self, c):
        import ie_cutscene; ie_cutscene.mode(1)
    def EndCutSceneMode(self, c):
        import ie_cutscene; ie_cutscene.mode(0)
    def StartCutScene(self, c, res):
        import ie_cutscene; return ie_cutscene.start(res, c)
    def CutSceneId(self, c, obj):
        import ie_cutscene; return ie_cutscene.cutscene_id(c, obj)
    def Dialogue(self, c, obj): return self.StartDialog(c, None, obj)
    def StartDialogueNoSet(self, c, obj): return self.StartDialog(c, None, obj)   # EE: talk with own dialogue
    def MoveViewPoint(self, c, pt, speed=0):
        u, v = ie_to_tile(c.area, pt[0], pt[1])
        log('CAMERA %s -> IE(%d,%d) tile(%d,%d)' % (c.ident, pt[0], pt[1], u, v))
        if IN_GAME:
            try:
                game.scroll_to(long(location_from_axis(u, v)))     # Temple+: smooth CenterOn
            except Exception as e:
                log('IE_ERR MoveViewPoint: %s' % e)
        return 1
    def MoveViewObject(self, c, obj, speed=0):
        log('CAMERA %s -> %s' % (c.ident, obj))
        if IN_GAME and obj is not None:
            try:
                game.scroll_to(obj)
            except Exception as e:
                log('IE_ERR MoveViewObject: %s' % e)
        return 1
    def HideGUI(self, c):
        import ie_cutscene; ie_cutscene.gui(0)
    def UnhideGUI(self, c):
        import ie_cutscene; ie_cutscene.gui(1)
    def ClearPartyEffects(self, c): return None
    def SpellCastEffect(self, c, actor, sound1, sound2, sound3, effect, speed, sequence):
        if IN_GAME and actor and effect == 15:  # SCEFFECT GLOW_INVOCATION
            game.particles('cast-Evocation-conj', actor)
    def SpellHitEffectPoint(self, c, src, point, effect, height=0):
        if IN_GAME and effect == 16:  # SHEFFECT DISINTEGRATE at an ARE point
            u, v = ie_to_tile(c.area, *point)
            game.particles('sp-Shatter-hit', location_from_axis(u, v))
    def SpellHitEffectSprite(self, c, src, tgt, eff, height=0):
        if IN_GAME and (tgt or c.me) is not None:
            try:
                # SHEFFECT.IDS: 1-8 spell school sparkles (AR1200: 5 CONJURATION = Caballus teleporting himself and
                # the goblin wave in), 21-30 summoning; ToEE has school cast particles for conjuration/illusion only
                p_ = eff == 7 and 'cast-Illusion-Conj' or 'sp-Summon Monster I'   # owner prefers the summon hexagram
                game.particles(p_, tgt or c.me)
            except Exception as e:
                log_once('vvc', 'IE_ERR SpellHitEffectSprite: %s' % e)
    def PlaySequence(self, c, obj, seq):
        play_sequence(obj, seq, c)
    def PlayNamedSequence(self, c, name, seq):
        if IN_GAME:
            import ie_doors
            if ie_doors.show_sequence(c.area, name, seq):
                return
        self.PlaySequence(c, N(c, name), seq)
    def FadeToColor(self, c, pt, n=0):
        secs = max(1, (pt[0] if isinstance(pt, tuple) else 0) // 15)
        if IN_GAME:
            try:
                game.fade(0, 0, 0, secs + 1)     # ToEE: fade out and back in (no separate hold)
            except Exception as e:
                log('IE_ERR fade: %s' % e)
        return secs
    def FadeFromColor(self, c, pt, n=0): return max(1, (pt[0] if isinstance(pt, tuple) else 0) // 15)
    def SaveGame(self, c, strref): log('SAVEGAME %s (skipped)' % strref)
    def ResetJoinRequests(self, c): return None
    # cutscene staging (AR1200 goblin attack): saved locations, jumps, waits, doors
    def SetSavedLocation(self, c):
        if IN_GAME and c.me is not None:
            _saved[c.ident] = c.me.location
    def SetSavedLocationPoint(self, c, x, y=None, facing=None):
        # IWD2 takes three integers. Older generated scripts pass a point.
        if isinstance(x, (tuple, list)):
            x, y = x
        u, v = ie_to_tile(c.area, x, y)
        _saved[c.ident] = location_from_axis(u, v)
    def JumpToSavedLocation(self, c):
        loc = _saved.get(c.ident)
        if IN_GAME and c.me is not None and loc:
            c.me.move(loc, 0.0, 0.0)
    def FaceSavedLocation(self, c, obj=None):
        return None
    def JumpToPoint(self, c, pt):
        u, v = ie_to_tile(c.area, pt[0], pt[1])
        log('JUMP %s -> tile(%d,%d)' % (c.ident, u, v))
        if IN_GAME and c.me is not None:
            c.me.move(location_from_axis(u, v), 0.0, 0.0)
    def MoveViewPointUntilDone(self, c, pt, speed=0):
        self.MoveViewPoint(c, pt, speed)
        return 2
    def SmallWaitRandom(self, c, lo, hi): return max(1, random.randint(lo, max(lo, hi)) // 15)
    def WaitRandom(self, c, lo, hi): return random.randint(lo, max(lo, hi))
    def WaitAnimation(self, c, *args): return 1
    def PlaySoundPoint(self, c, res, pt):
        log_once('snd:' + res, 'IE_SOUND %s (IE sounds are not converted)' % res)
    def OpenDoor(self, c, door):
        if IN_GAME and door is not None:
            try:
                if not (door.portal_flags_get() & OPF_OPEN):
                    door.portal_flag_unset(OPF_LOCKED); door.portal_toggle_open()
                log('DOOR open %s' % door)
            except Exception as e:
                log('IE_ERR OpenDoor: %s' % e)
    def CloseDoor(self, c, door):
        door = N(c, door)
        if IN_GAME and door and door.type == obj_t_portal and door.portal_flags_get() & OPF_OPEN:
            import ie_doors
            ie_doors.script_close(door)
    def SendTrigger(self, c, target, number):
        if IN_GAME and target and target.type == obj_t_portal:
            import ie_doors
            ie_doors.signal(target, c.me, number)
    def Unlock(self, c, door):
        if IN_GAME and door is not None:
            try:
                door.portal_flag_unset(OPF_LOCKED)
            except Exception:
                pass
    def RandomWalk(self, c):
        if IN_GAME and c.me is not None:
            x, y = location_to_axis(c.me.location)
            _walk(c.me, x + random.randint(-3, 3), y + random.randint(-3, 3))
        return 2
    def HideCreature(self, c, obj=_MISSING, flag=1):
        # a named target that is not there (destroyed, never spawned: AR1200.BCS hides DEAD_BODY_xx, Swift_Thomas ...)
        # does nothing; it used to fall back to c.me, which for an area script is the party leader
        o = c.me if obj is _MISSING else obj
        if IN_GAME and o is not None:
            (o.object_flag_set if flag else o.object_flag_unset)(OF_OFF)
    def SetTeamBit(self, c, bit, enabled):
        if c.me is not None:
            key = 'IE_TEAM_BITS:' + str(c.me.id)
            value = ie_vars.get(key)
            ie_vars.put(key, value | bit if enabled else value & ~bit)

    def Ally(self, c):
        self.ChangeEnemyAlly(c, c.me, ie_allegiance.ALLY)

    def ChangeEnemyAlly(self, c, obj, ea):
        if not IN_GAME or not obj or obj.type != obj_t_npc:
            return
        if ie_allegiance.hostility(ea) == 'hostile':
            ident, area = _bound.get(_key(obj), (c.ident, c.area))
            self.Enemy(Ctx(obj, c.other, ident, area or c.area), ea)
            return
        was_hostile = _kos(obj)
        ie_allegiance.change(obj, ea)
        if was_hostile:
            obj.ai_stop_attacking()

    # ---- spells (ie_spellrt: IE resref / SPELL.IDS -> Temple+ spell via the converter's ie_spellmap). A cast takes
    # one IE round (6 s); Temple+ runs it as a normal cast action of the caster.
    def _cast(self, c, obj, spell, mode, pt=None):
        if not IN_GAME:
            log('SPELL %s %s -> %r' % (mode, spell, obj))
            return None if mode == 'apply' else 6
        import ie_spellrt
        if mode == 'apply' and ie_spellrt.resref(spell) == 'spwi084':
            # This IWD2 script effect only changes translucency. The adjacent
            # area-flag actions implement the actor's actual invulnerability.
            # An unmapped visual effect must not defer those actions to combat.
            return None
        if mode == 'really' and obj:
            blast = (ie_spellrt.entry(ie_spellrt.resref(spell)) or {}).get('staff_blast')
            if blast:
                if not MODE['dry']:
                    ie_spellrt.staff_blast(c.me, obj, blast)
                return None
        r = _round_for(c)
        if MODE.get('probe') and (mode != 'apply' or obj is None or obj == c.me):
            MODE['fail'].append('%s %s' % (mode, spell)); return None
        if r is not None and (mode != 'apply' or obj is None or obj == c.me):
            import ie_spellrt
            res = ie_spellrt.resref(spell)
            tgt = obj
            if pt is not None and tgt is None:
                tgt = ie_spellrt._near_point(c.me, ie_to_tile(c.area, pt[0], pt[1]))
            m = 'force' if mode == 'apply' else mode
            if MODE['dry']:
                code, p = r.check_spell(res, tgt, m)
                if code:
                    MODE['fail'].append('%s %s: %s' % (mode, res, _reason(code)))
            else:
                r.plan_spell(res, tgt, m)
            return None
        if pt is not None and obj is None and _cutscene_on():
            return _cutscene_spell_fx(c, spell, pt)     # IWD2 12cSpn1a: Caballus' fireball blows the palisade wall
        try:
            import ie_spellrt
            ie_spellrt.LOG[0] = LOG_PATH
            launch = getattr(c, 'region_launch', None)
            if launch and pt is not None and mode == 'force':
                beam = (ie_spellrt.entry(ie_spellrt.resref(spell)) or {}).get('prism_beam')
                if beam:
                    ie_spellrt.prism_beam(_ie_to_tile_point(c.area, *launch), _ie_to_tile_point(c.area, *pt), beam)
                    return None  # the point spell has zero casting time
            point = ie_to_tile(c.area, pt[0], pt[1]) if pt is not None else None
            cast = ie_spellrt.cast(c.me, spell, obj, mode, point)
            # The Ice Temple lever fires nine instant point effects. An
            # unmapped projectile starts no Temple+ cast or animation.
            if cast is None and point is not None and getattr(c, 'door_script_key', None):
                return None
        except Exception as e:
            log('IE_ERR spell %s %s: %s' % (mode, spell, e))
        # IE ApplySpell applies an effect immediately. In AR4102 the first
        # visit flag follows thirteen applications in the same response.
        return None if mode == 'apply' else 6
    def Spell(self, c, obj, spell): return self._cast(c, obj, spell, 'spell')
    def SpellNoDec(self, c, obj, spell): return self._cast(c, obj, spell, 'spell')
    def ForceSpell(self, c, obj, spell): return self._cast(c, obj, spell, 'force')
    def ForceSpellRange(self, c, obj, spell): return self._cast(c, obj, spell, 'force')
    def ReallyForceSpell(self, c, obj, spell): return self._cast(c, obj, spell, 'really')
    def ReallyForceSpellDead(self, c, obj, spell): return self._cast(c, obj, spell, 'really')
    def ApplySpell(self, c, obj, spell): return self._cast(c, obj, spell, 'apply')
    def SpellPoint(self, c, pt, spell): return self._cast(c, None, spell, 'spell', pt)
    def SpellPointNoDec(self, c, pt, spell): return self._cast(c, None, spell, 'spell', pt)
    def ForceSpellPoint(self, c, pt, spell): return self._cast(c, None, spell, 'force', pt)
    def ForceSpellPointRange(self, c, pt, spell): return self._cast(c, None, spell, 'force', pt)
    def ReallyForceSpellPoint(self, c, pt, spell): return self._cast(c, None, spell, 'really', pt)
    # EE ...RES forms compile to the same opcode (the resref arrives in the spell slot), but keep the names callable
    SpellRES, ForceSpellRES, ReallyForceSpellRES, ApplySpellRES = Spell, ForceSpell, ReallyForceSpell, ApplySpell
    SpellPointRES, ForceSpellPointRES, ReallyForceSpellPointRES = SpellPoint, ForceSpellPoint, ReallyForceSpellPoint

A = _Actions()

def _cutscene_spell_fx(c, spell, pt):
    """A spell cast at a point inside a cutscene is staging (a fireball at the wall that the next action opens): the
    caster's cast animation + the Temple+ spell's hit particles at the point, no real spell (a real Fireball there
    hit the still hidden goblin wave around the caster and stalled the cutscene)."""
    try:
        import ie_spellrt
        e = ie_spellrt.entry(ie_spellrt.resref(spell)) or {}
        name = (e.get('n') or '').replace(' ', '-')
        x, y = ie_to_tile(c.area, pt[0], pt[1])
        loc = location_from_axis(x, y)
        if c.me is not None:
            try:
                c.me.turn_towards_loc(loc)
            except Exception:
                pass
            play_sequence(c.me, 3, c)      # CONJURE
        if name:
            # the script waits 1 s after the cast, then opens the wall: land the hit with the wall opening
            try:
                game.timevent_add(_fx_hit, ('sp-%s-Hit' % name, loc), 900, 1)
            except Exception:
                game.particles('sp-%s-Hit' % name, loc)
        log('CUTSCENE_SPELL_FX %s (%s) at tile(%d,%d)' % (spell, name, x, y))
    except Exception as ex:
        log('IE_ERR cutscene spell fx %s: %s' % (spell, ex))
    return 0

def _fx_hit(p, loc):
    game.particles(p, loc)

def _obj_is(a, b):
    """True if a and b are the same ToEE/offline object (identity, else matching .id)."""
    if a is b:
        return True
    if a is None or b is None:
        return False
    aid, bid = getattr(a, 'id', None), getattr(b, 'id', None)
    return aid is not None and aid == bid


def _bark_blocked(obj):
    """True when a bark should not be shown: this creature is in dialogue, or the modal dialogue UI is up.

    float_line uses the dialogue system, so a bark during a conversation cuts the current VO and appends
    to the dialogue history. Heartbeat scripts of the talking NPC are also paused in tick(); this is the
    shared backstop for every FloatMessage / DisplayString* path, including area scripts and other NPCs.
    """
    for rec in _DIALOG.values():
        if _obj_is(rec.get('npc'), obj):
            return True
    return _dialog_ui_state() is True


def ie_bark(obj, strref, txt=None):
    """Shared utility for converted IE barks (FloatMessage, DisplayStringHead, DisplayString,
    DisplayStringNoNameDlg / DisplayStringNoName). Speaks them as dialogue-line speech bubbles,
    except while a dialogue is open with that creature or the modal dialogue UI is up."""
    if obj is None or _bark_blocked(obj):
        return 0
    if txt is None:
        txt = text(strref)
    speech_bubble(obj, strref, txt)
    return 0


def speech_bubble(o, strref, txt):
    """Floating text as a ToEE speech bubble (objhndl.float_line on the shared ie_barks dialog file: line id = strref;
    the bubble stays up for the length of the line). Fallback: the short float_text_line. Callers should use ie_bark
    so the during-dialogue pause is applied; this only draws the bubble."""
    try:
        import ie_strings
        sid = getattr(ie_strings, 'BARKS_SID', 0)
    except ImportError:
        sid = 0
    if sid and isinstance(strref, _NUM):
        old = None
        try:
            old = o.scripts[san_dialog]
            o.scripts[san_dialog] = sid
            o.float_line(int(strref), game.leader)
            return
        except Exception as e:
            log_once('bubble:%s' % strref, 'IE_ERR speech bubble %s on %s (dialog script %r): %s' % (strref, o, old, e))
        finally:
            if old is not None:
                try:
                    o.scripts[san_dialog] = old
                except Exception:
                    pass
    try:
        o.float_text_line(txt, 0)
    except Exception:
        pass

# IE SEQ.IDS -> ToEE: ('anim', id) = objhndl.anim_goal_push(id) (ToEE animate ids: 76 + NormalAnimType, e.g. 94 =
# conjuration casting as in ToEE's own Jaroo script), 'fall' = fall_down(), 'hit' = hit-by-weapon, 'attack' = swing.
SEQUENCES = {0: 'attack', 11: 'attack', 12: 'attack', 13: 'attack', 8: 'attack',   # ATTACK*, SHOOT
             2: ('anim', 76 + 16), 3: ('anim', 76 + 18),                         # CAST, CONJURE
             4: 'hit', 5: 'fall', 16: 'fall', 1: ('anim', 76 + 3),               # DAMAGE, DIE, SLEEP, AWAKE (get up)
             14: ('anim', 76 + 34), 15: ('anim', 76 + 32),                        # EMERGE (unconceal), HIDE (conceal)
             6: ('anim', 76 + 7), 9: ('anim', 76 + 7)}                            # HEAD_TURN, TWITCH -> examine

def play_sequence(obj, seq, c=None):
    try:
        seq = int(seq)
    except Exception:
        seq = {'attack': 0, 'cast': 2, 'conjure': 3, 'damage': 4, 'die': 5, 'sleep': 16, 'awake': 1}.get(str(seq).lower(), -1)
    how = SEQUENCES.get(seq)
    log('SEQUENCE %s %s -> %s' % (obj, seq, how))
    if not IN_GAME or obj is None or how is None:
        return None
    try:
        if how == 'fall':
            obj.fall_down()
        elif how == 'hit':
            src = (c and c.me is not obj and c.me) or game.leader
            obj.anim_goal_push_hit_by_weapon(src)
        elif how == 'attack':
            tgt = _nearest_enemy(obj) or (game.leader if obj not in game.party else None)
            if tgt is not None:
                obj.anim_goal_push_attack(tgt, random.randint(0, 2), 0, 0)
        else:
            obj.anim_goal_push(how[1])
    except Exception as e:
        log('IE_ERR PlaySequence: %s' % e)
    return None

def _on_waypoints(o):
    if o.type != obj_t_npc:
        return False
    try:
        return (o.npc_flags_get() & (ONF_WAYPOINTS_DAY | ONF_WAYPOINTS_NIGHT)) != 0
    except Exception:
        return 0

def _walk(o, u, v):
    loc = location_from_axis(u, v)
    if o.type == obj_t_npc:   # An idle NPC walks back to its standpoint.
        try:
            for sp in (STANDPOINT_DAY, STANDPOINT_NIGHT):
                o.standpoint_set(sp, -1, loc, game.leader.map, 0.0, 0.0)
        except Exception as e:
            log_once('standpoint', 'IE_ERR standpoint_set: %s' % e)
    try:
        o.run_to(loc)       # Temple+: makes NPCs path to the location (walk/run per AI)
    except Exception:
        o.move(loc)

def _destroy_with_inventory(o):
    # IE despawns the creature together with what it is still carrying. Its
    # baked equipment has independent map files that otherwise reappear on load.
    if o.type == obj_t_npc:
        field = obj_f_critter_inventory_list_idx
        carried = {}
        for i in range(o.obj_get_idx_obj_size(field)):
            item = o.obj_get_idx_obj(field, i)
            if item and item.obj_get_obj(obj_f_item_parent) == o:
                carried[item.id] = item
        for item in carried.values():
            item.destroy()
    o.destroy()

def _destroy(o):
    try:
        _destroy_with_inventory(o)
    except Exception:
        pass
    return 1

def create_item_in_inventory(proto, obj):
    try:
        it = game.obj_create(proto, obj.location)
        obj.item_get(it)
    except Exception as e:
        log('IE_ERR create item %s: %s' % (proto, e))

# XPLIST.2DA style rows used by AddXP2DA (filled from the player's 2DA by the converter: ie_xp.py)
XP2DA = {}
CHALLENGE_XP = []
try:
    import ie_xp
    XP2DA = ie_xp.XP
    CHALLENGE_XP = getattr(ie_xp, 'CHALLENGE_XP', [])
except ImportError:
    pass

# IE area -> ToEE map id (+ placements), written by the converter as ie_areas.py
AREA_MAPS = {}
CLASS_LEVELS = dict((code, (name.replace('class_', 'stat_level_'),)) for code, name in MAPS['class'].items())
try:
    import ie_areas
    AREA_MAPS = ie_areas.MAPS
    CLASS_LEVELS = getattr(ie_areas, 'CLASS_LEVELS', CLASS_LEVELS)
    for _a, _p in getattr(ie_areas, 'PLACEMENTS', {}).items():
        set_placement(_a, *_p)
except ImportError:
    pass

# text lookup for strrefs used by actions (FloatMessage...); the converter writes ie_strings.py from dialog.tlk
STRINGS = {}
try:
    import ie_strings
    STRINGS = ie_strings.STRINGS
except ImportError:
    pass

# IE journal -> ToEE logbook: every journal strref is one ToEE quest (ie_journal.py, mes/gamequestlog.mes)
JOURNAL = {}
try:
    import ie_journal
    JOURNAL = ie_journal.JOURNAL
except ImportError:
    pass

def journal_add(strref, kind=None):
    q = JOURNAL.get(strref)
    kind = kind or (q and q[1]) or 'quest'
    log('JOURNAL %s %d -> quest %s: %s' % (kind, strref, q and q[0], text(strref)[:60]))
    if q is None or not IN_GAME:
        return 0
    try:
        cur = game.quests[q[0]].state
        if kind == 'erase':                        # superseded IE entry: hide it (qs_unknown)
            game.quests[q[0]].state = 0
            return 1
        want = 4 if kind == 'done' else 2          # qs_completed / qs_accepted
        if cur < want:
            game.quests[q[0]].state = want
    except Exception as e:
        log('IE_ERR journal %d: %s' % (strref, e))
    return 1

def text(strref):
    return STRINGS.get(strref, '[strref %d]' % strref)

# ------------------------------------------------------------------------------------------------ scripts
DEBUG_BLOCKS = False
_lastblock = {}
ROUND_SECS = 1      # IE evaluates scripts once per AI round (~1 s)
_last_tick = {}
_first = {}

def run_script(c, blocks):
    """IE script round: blocks = [(cond_fn, [(weight, [action_fns])])]. Top-down; the first block whose condition
    holds runs one weighted-random response. If that response ends with Continue(), evaluation goes on."""
    for cond, responses in blocks:
        click = c.events.get('Clicked')
        try:
            ok = cond(c)
        except Exception as e:
            log('IE_ERR condition in %s: %s' % (c.ident, e)); ok = False
        if not ok:
            if click is not None:
                c.events['Clicked'] = click
            continue
        resp = _pick(responses)
        if resp is None:
            continue
        bi = blocks.index((cond, responses)) if DEBUG_BLOCKS else -1
        if DEBUG_BLOCKS and _lastblock.get(c.ident) != bi:
            _lastblock[c.ident] = bi
            log('BLOCK %s #%d' % (c.ident, bi))
        acts = list(resp)
        cont = bool(acts) and getattr(acts[-1], 'is_continue', False)
        if cont and click is not None:
            c.events['Clicked'] = click
        if MODE['round']:
            # combat round (san_start_combat): dry-run the response first; if one of its Spell/Attack actions is not
            # feasible right now (no slot, out of range, no LOS, target already affected, ...) the block does not fire
            # and evaluation falls through to the next block, as if its trigger had been false.
            MODE['dry'] = True; MODE['fail'] = []
            try:
                for fn in acts:
                    try:
                        fn(c)
                    except Exception:
                        pass
            finally:
                MODE['dry'] = False
            if MODE['fail']:
                log('BLOCK %s #%d not feasible: %s' % (c.ident, blocks.index((cond, responses)), '; '.join(MODE['fail'])))
                continue
        elif IN_GAME and _hostile_npc(c.me):
            # a hostile creature outside a combat round: Spell/Attack would start combat out of turn order (the cast
            # used to land before round 1).  Defer the block: KOS makes Temple+ start combat, and the round evaluates it.
            MODE['dry'] = True; MODE['probe'] = True; MODE['fail'] = []
            try:
                for fn in acts:
                    try:
                        fn(c)
                    except Exception:
                        pass
            finally:
                MODE['dry'] = False; MODE['probe'] = False
            if MODE['fail']:
                if _lastdefer.get(c.ident) != blocks.index((cond, responses)):
                    _lastdefer[c.ident] = blocks.index((cond, responses))
                    log('DEFER %s #%d to the combat round: %s' % (c.ident, _lastdefer[c.ident], '; '.join(MODE['fail'])))
                return True
        pend = getattr(c, 'pending', None)
        if pend is not None and not MODE['round']:
            # IE (GemRB Scriptable::ExecuteScript): a Continue()d response is only queued; triggers further down,
            # also in the next script slots, still see the old state (main f0052ef: efpikwrn / Hrothgar).
            if cont:
                pend.extend(acts[:-1]); continue
            acts = pend + acts; del pend[:]
        # Continue controls block evaluation. Queuing it after a timed final
        # action would leave a finished control busy and swallow the next click.
        run_actions(c, acts[:-1] if cont else acts)
        if not cont:
            return True
    return False

def _pick(responses):
    tot = sum([w for w, a in responses])
    if tot <= 0:
        return responses and responses[0][1] or None
    r = random.randint(1, tot)
    for w, a in responses:
        r -= w
        if r <= 0:
            return a
    return responses[-1][1]

def _cutscene_on():
    try:
        import ie_cutscene
        return ie_cutscene.active()
    except ImportError:
        return False

_swapped = {}      # (ident, module name) -> replacement module or None (ChangeCurrentScript); memory only

def _live_scripts(ident, scripts):
    out = []
    for m in scripts:
        seen = 0
        while m is not None and (ident, m.__name__) in _swapped and seen < 8:
            m = _swapped[(ident, m.__name__)]; seen += 1
        if m is not None:
            out.append(m)
    return out

def tick(obj, ident, area, scripts, force=False):
    """Run one script round for a creature/area. `scripts` = list of generated BCS modules in IE priority order
    (override, specifics, class, race, general, default). Throttled to ROUND_SECS; skipped while the object's
    action queue is busy (unless an event is pending)."""
    # Temple+ can deliver a queued heartbeat even after the area pass hides a
    # placement. Only the difficulty variant selected for this visit runs AI.
    if area and obj is not None:
        actor = _ident_actor(area, ident)
        placement = (_actor_placements(area, actor) or {}).get(ident, {}) if actor else {}
        if not area_spawn_allowed(placement):
            return
    ident, area = who(obj, ident, area)
    now = _now()
    ev = _events.setdefault(ident, {})
    if ident not in _first:
        _first[ident] = 1; ev['OnCreation'] = obj
        bind(obj, ident, area)
        script_ai(obj, ident, scripts)
    if not force and now - _last_tick.get(ident, -99) < ROUND_SECS:
        return
    if _cutscene_on():
        return                         # IE: creature scripts pause in cutscene mode
    if _pause_scripts_for_dialog(obj, ident):
        return                         # IE-like: the talking creature's scripts pause; timers are left alone
    if not MODE['round'] and IN_GAME and _in_combat(obj):
        return                         # turn-based combat: the critter's script runs from san_start_combat only
    _last_tick[ident] = now
    if _busy.get(ident, 0) > now and not ev:
        return
    c = Ctx(obj, None, ident, area, ev)
    c.pending = []
    for m in _live_scripts(ident, scripts):
        c.script = m
        if run_script(c, m.BLOCKS):
            break
    if c.pending:
        run_actions(c, c.pending)                         # only Continue()d responses matched this round
    # IE: AttackedBy/HitBy are true for one script round; left pending they also bypassed the busy check above, so
    # a heal cast was issued again on the next tick before the first resolved (double-spent IE count, EE test)
    for k in ('AttackedBy', 'HitBy'):
        ev.pop(k, None)

def script_ai(obj, ident, scripts):
    """SPL-ADJ-18: a creature whose IE scripts cast spells keeps only the non-spell part of its Temple+ AI strategy."""
    if not IN_GAME or not [m for m in scripts if getattr(m, 'CASTS', False)]:
        return
    try:
        import ie_spellrt
        if ie_spellrt.script_first(obj):
            log('SCRIPT_AI %s: IE script casts; Temple+ strategy without spells' % ident)
    except Exception as e:
        log('IE_ERR script_ai %s: %s' % (ident, e))

_lastdefer = {}

def _hostile_npc(obj):
    try:
        return (obj is not None and obj.type == obj_t_npc and obj.leader_get() == OBJ_HANDLE_NULL
                and (obj.npc_flags_get() & ONF_KOS) != 0)
    except Exception:
        return False

def _in_combat(obj):
    try:
        # Hidden waves have no combat turn. Their heartbeat still evaluates the reveal script.
        return game.combat_is_active() and obj.type == obj_t_npc and not (obj.object_flags_get() & OF_OFF)
    except Exception:
        return False

def _round_for(c):
    """The ie_combat.Round being planned for this actor, or None (outside san_start_combat / another actor)."""
    if not MODE['round'] or not IN_GAME:
        return None
    import ie_combat
    r = ie_combat.CUR[0]
    return r if r is not None and c.me == r.npc else None

def _reason(code):
    import ie_combat
    return ie_combat.REASON.get(code, code)

def _foes(me):
    out = []
    try:
        for o in game.obj_list_vicinity(me.location, OLC_CRITTERS):
            if o != me and not _dead(o) and _hostile(me, o):
                out.append(o)
    except Exception:
        pass
    return out

def scriptless_combat_turn(obj, area):
    # Temple+ starts its ordinary monster AI if a turn script returns RUN_DEFAULT.
    # Destructible kegs can be attacked, but have no turn actions of their own.
    if area:
        if area in ('AR2102', 'I2AR2102') and IN_GAME:
            import ie_bakert
            ie_bakert.ready_company_melee(obj, area)
        try:
            data = __import__('ie_bake_i2' + area.lower())
        except ImportError:
            return RUN_DEFAULT
        spec = data.OBJS.get(str(obj.id), {}).get('spec', {})
        if spec.get('family') == 'keg':
            return SKIP_DEFAULT
    return RUN_DEFAULT


def combat_round(obj, ident, area, scripts):
    """san_start_combat, every turn of the critter: one IE script round with feasibility checks (ie_combat). The
    first feasible block's Spell/Attack becomes this round's Temple+ strategy; with no feasible block the converted
    static strategy is the fallback. Both end in "stop", so Temple+ never adds its own DefaultCast."""
    ident, area = who(obj, ident, area)
    if not IN_GAME:
        return 1
    if area in ('AR2102', 'I2AR2102'):
        import ie_bakert
        ie_bakert.ready_company_melee(obj, area)
    if ident not in _first:
        _first[ident] = 1; bind(obj, ident, area); script_ai(obj, ident, scripts)
    _busy.pop(ident, None)
    import ie_combat, ie_spellrt
    ie_combat.LOG[0] = LOG_PATH; ie_spellrt.LOG[0] = LOG_PATH
    def run(r):
        MODE['round'] = True
        try:
            tick(obj, ident, area, scripts, force=True)
        finally:
            MODE['round'] = False; MODE['dry'] = False
    return ie_combat.round_start(obj, ident, _foes(obj), run, ie_spellrt.strategy_of(obj), ie_spellrt.script_first_on())

def event(ident, name, other=None):
    """Hook helper for san_* handlers: record an IE event trigger (AttackedBy, HitBy, Die, Entered...)."""
    _events.setdefault(ident, {})[name] = other
    if name == 'Die' and ident:
        area = next((ar for idt, ar in _bound.values() if idt == ident), '')
        base = re.sub(r'#\d+$', '', str(ident)).lower()
        name = script_name(ident, area)
        death_vars(name, _death_counters.get((area.upper(), base), ()))

def script_name(ident, area=None):
    """IE script name of a converted creature: the ARE actor name for an area actor (IWD / IWD2 copy it over the CRE's
    script name, GemRB IWD2ScriptName), else the ident itself (spawns answer to their CRE / INI script name; further
    copies are ident#2, ident#3..)."""
    ident = str(ident)
    base = re.sub(r'#\d+$', '', ident)
    if area is None:
        for k, (idt, ar) in list(_bound.items()):
            if idt == ident:
                area = ar
                break
    if area:
        nm = _ident_actor(area, base)
        if nm:
            return nm
    return base

def _ident_actor(area, ident):
    area = (area or '').upper()
    if area not in _actor_names:
        m = {}
        for a_ in (area, 'I2' + area):
            try:
                for s_ in __import__('ie_creatures_' + a_.lower()).CREATURES:
                    if s_.get('ident') and s_.get('actor'):
                        m[s_['ident'].lower()] = s_['actor']
                        if s_.get('death_counters'):
                            _death_counters[area, s_['ident'].lower()] = s_['death_counters']
                break
            except Exception:
                pass
        try:
            import ie_spawnables
            data = ie_spawnables.INI_SPAWNS.get(re.sub('^I2', '', area), {})
            for group in data.get('enter', []) + data.get('events', []):
                for spawn in group.get('critters', []):
                    if spawn.get('ident') and spawn.get('script_name'):
                        m[spawn['ident'].lower()] = spawn['script_name']
        except ImportError:
            pass
        _actor_names[area] = m
    return _actor_names[area].get(ident.lower())

_actor_names = {}   # area -> {ident (lower): ARE actor name}
_death_counters = {}

def death_vars(name, counters=()):
    """What the IE engine does when a creature with script name `name` dies (GemRB Actor::Die): GLOBAL
    "SPRITE_IS_DEAD<name>" += 1 (IWD, BG) and "_DEAD<name>" += 1 (IWD2), counted, so 'four beetles dead' checks
    work; plus "<name>_DEAD" = 1 (BG2 SetDeathVar style). (Both counters: the var store has no slot limit.)"""
    n = re.sub(r'\s+', '', str(name or '').lower())
    explicit = [str(v).strip().lower() for v in counters if v and str(v).strip().lower() != 'none']
    for var in explicit:
        _bump('GLOBAL:' + var, 1)
    if not n or n == 'none':
        return
    for k in ('GLOBAL:sprite_is_dead' + n, 'GLOBAL:_dead' + n):
        _bump(k, 1)
    if n + '_dead' not in explicit:
        _bump('GLOBAL:%s_dead' % n, 0)

def _bump(k, inc):
    """inc 1: += 1; inc 0: = 1"""
    v = ie_vars.get(k) + 1 if inc else 1
    ie_vars.put(k, v)
    log('SET %s = %d (death)' % (k, v))

def loop(obj, ident, area, mods, period_ms=1000):
    """Drive tick() from a time event (used for area scripts and in tests; creatures use san_heartbeat)."""
    _loops[ident] = (obj, area, mods, period_ms)
    game.timeevent_add(_loop_step, (obj, ident), period_ms, 1)

_loops = {}

def _loop_step(obj, ident):
    ent = _loops.get(ident)
    if not ent:
        return 1
    o, area, mods, period = ent
    try:
        tick(o, ident, area, mods, force=True)
    except Exception as e:
        log('IE_ERR tick %s: %s' % (ident, e))
    game.timeevent_add(_loop_step, (obj, ident), period, 1)
    return 1

def stop_loop(ident):
    _loops.pop(ident, None)

def CONT(c):
    """Continue(): marks a response whose script evaluation goes on to the next block."""
    return CONTINUE
CONT.is_continue = True

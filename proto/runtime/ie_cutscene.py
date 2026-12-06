"""IE area scripts and cutscenes in ToEE (Temple+ python).

* Area scripts (ARE header script, e.g. AR1000.BCS -> ie_bcs_ar1000_area): evaluated once per second while the party
  leader is on the area's map (ie_areas.SCRIPTS / MAPS). Started from ie_bakert's area pass on every map load; a
  generation counter retires stale loops (time events are pickled into saves, so their args stay plain values).
* Cutscenes (StartCutScene("res") -> ie_bcs_<res>_area): IE runs every true block of a cutscene script once, each
  block on its own actor (CutSceneId) and action queue; Wait/SmallWait/MoveToPoint delays come from ie_runtime's
  queue. Cutscene mode (StartCutSceneMode .. EndCutSceneMode) pauses the creature scripts and is reported by
  InCutsceneMode(). Party mouse input is locked by a full-screen invisible tpgui button (Temple+ python UI) that
  swallows clicks until EndCutSceneMode (or the 120 s safety timeout).
* Each cutscene block's actions run on its CutSceneId actor's own queue: two blocks for the same actor run one after
  the other (IE action-queue semantics), not at the same time.
"""
from toee import *
from utilities import location_from_axis
import ie_runtime as rt

STATE = {'gen': 0, 'cut': 0, 'cut_since': 0, 'hook': 0}   # hook: Temple+ map_tick.on_tick drives the area scripts
AREA_TICK_MS = 1000
_area = {}          # area -> (gen, module)

NEWGAME_FLAG = 991  # ToEE global var: the new-game IE globals are set (ie_areas.NEWGAME, e.g. IWD2 CHAPTER = -1)

def new_game_init():
    try:
        import ie_areas
        ng = getattr(ie_areas, 'NEWGAME', {})
    except ImportError:
        return
    if not ng or game.global_vars[NEWGAME_FLAG]:
        return
    game.global_vars[NEWGAME_FLAG] = 1
    for k, v in sorted(ng.items()):
        rt.set_var(None, k, 'GLOBAL', v)

def area_start(area):
    """(Re)start the area script loop of `area` (idempotent per map load)."""
    A_ = area.upper()
    new_game_init()
    if rt.targos_guard is not None and game.party and game.leader.map == rt.AREA_MAPS.get(A_):
        rt.sync_targos_reputation()
    try:
        if game.leader.map == rt.AREA_MAPS.get(A_):
            import ie_spawn
            ie_spawn.hook_rest()          # Co8 resting -> ARE rest tables on IE maps
            ie_spawn.area_spawns(A_)      # area .INI enter= spawns
    except Exception as e:
        rt.log('IE_ERR area spawns %s: %s' % (A_, e))
    try:
        import ie_areas
        name = getattr(ie_areas, 'SCRIPTS', {}).get(A_)
        if not name:
            return 0
        mod = __import__(name)
    except ImportError:
        return 0
    if STATE['hook']:
        if A_ in _area:
            return 1                  # engine tick: already running for this map visit
        try:
            if game.leader.map != rt.AREA_MAPS.get(A_):
                return 0              # a critter of another area woke up here: its area script is not this map's
        except Exception:
            pass
    STATE['gen'] += 1
    _area[A_] = (STATE['gen'], mod)
    if A_ == 'AR2102' and game.leader.map == rt.AREA_MAPS.get(A_):
        # The bridge can enter initiative before its first NPC heartbeat; on a
        # restored arrival save that heartbeat may wait until the fight ends.
        import ie_bakert
        ie_bakert.area_pass('I2AR2102')
    ev = rt._events.setdefault('area_' + A_, {})
    ev['OnCreation'] = game.leader     # IE: OnCreation() is true on the first script round after the area loads
    rt.log('AREA_SCRIPT %s start (%s)%s' % (A_, name, STATE['hook'] and ' [engine tick]' or ''))
    if not STATE['hook']:     # fallback for Temple+ builds without the map tick: game-clock time event loop
        game.timeevent_add(_area_step, (A_, STATE['gen']), 500)
    return 1

def map_tick(map_id, elapsed_ms):
    """Temple+ engine tick (map_tick.on_tick): run the area script(s) of the current map."""
    if not STATE['hook']:
        STATE['hook'] = 1; rt.log('AREA_SCRIPT engine map tick active (%d ms)' % AREA_TICK_MS)
    for area, m in rt.AREA_MAPS.items():
        if m != map_id:
            continue
        if area not in _area:         # e.g. the map tick ran before the first critter heartbeat
            area_start(area)
        if area in _area:
            _run_area(area, _area[area][1])
    for area in [a for a in _area.keys() if rt.AREA_MAPS.get(a) != map_id]:
        _area.pop(area, None); rt.log('AREA_SCRIPT %s stop (left the map)' % area)
    return AREA_TICK_MS

def _area_step(area, gen):
    if STATE['hook']:
        return 1                      # the engine tick took over
    ent = _area.get(area)
    if not ent or ent[0] != gen:
        return 1
    try:
        l = game.leader
        if l == OBJ_HANDLE_NULL or l.map != rt.AREA_MAPS.get(area):
            _area.pop(area, None); rt.log('AREA_SCRIPT %s stop (left the map)' % area)
            return 1
        _run_area(area, ent[1])
    except Exception as e:
        rt.log('IE_ERR area loop %s: %s' % (area, e))
    game.timeevent_add(_area_step, (area, gen), AREA_TICK_MS)   # always reschedule (an exception must not end the loop)
    return 1

try:
    from ie_container_scripts import SCRIPTS as CONTAINER_SCRIPTS
except ImportError:                     # older conversions have no inventory scripts
    CONTAINER_SCRIPTS = {}


def _run_containers(area):
    scripts = CONTAINER_SCRIPTS.get(area.upper())
    if not scripts:
        return
    import ie_itemrt
    for spec in ie_itemrt.CONTAINERS.get(area.upper(), ()):
        module = scripts.get(spec['name'])
        if not module or not spec.get('toee'):
            continue
        ident = spec['name'].lower()
        if rt._busy.get(ident, 0) > rt._now():
            continue
        x, y = map(int, spec['toee'])
        loc = location_from_axis(x, y)
        boxes = [o for o in game.obj_list_vicinity(loc, OLC_CONTAINER) if o.location == loc and o.proto == spec['proto']]
        if len(boxes) == 1:
            c = rt.Ctx(boxes[0], None, ident, area, rt._events.setdefault(ident, {}))
            rt.run_script(c, __import__(module).BLOCKS)


def _run_area(area, mod):
    l = game.leader
    if l == OBJ_HANDLE_NULL:
        return
    try:
        import ie_spawn
        ie_spawn.tick(area)           # INI events= (timed) spawns
    except Exception as e:
        rt.log_once('spawntick', 'IE_ERR spawn tick %s: %s' % (area, e))
    try:
        _run_containers(area)
    except Exception as e:
        rt.log_once('containers:' + area, 'IE_ERR container script %s: %s' % (area, e))
    ident = 'area_' + area
    if rt._busy.get(ident, 0) <= rt._now():
        c = rt.Ctx(l, None, ident, area, rt._events.setdefault(ident, {}))
        try:
            rt.run_script(c, mod.BLOCKS)
        except Exception as e:
            rt.log('IE_ERR area script %s: %s' % (area, e))

# ------------------------------------------------------------------------------------------------ cutscenes
_LOCK = {'w': None, 'clicks': 0}

BAR_TGA = 'art/interface/ie2toee/cs_bar.tga'     # written by the builder (ie_rest_patch.write_ui_art): opaque black
WASH_TGA = 'art/interface/ie2toee/cs_wash.tga'   # black at ~25% alpha

def _screen_h():
    """UI height = Temple+ renderHeight from the player's TemplePlus.ini (no Python API exposes it)."""
    try:
        import os
        p = os.path.join(os.environ.get('USERPROFILE', ''), 'Saved Games', 'TemplePlus', 'TemplePlus.ini')
        h = {}
        for line in open(p).readlines():
            if '=' in line:
                k, v = line.split('=', 1); h[k.strip().lower()] = v.strip()
        return int(h.get('renderheight') or h.get('windowheight') or 768)
    except Exception:
        return 768

def _letterbox(root):
    """IE cutscene look: black bars top and bottom plus a light dark wash over the view."""
    try:
        h = _screen_h(); bar = max(40, h / 9)
        w = root.add_image(WASH_TGA)
        if w is not None:
            w.x, w.y, w.width, w.height = 0, 0, 4096, 4096
        for y in (0, h - bar):
            b = root.add_image(BAR_TGA)
            if b is not None:
                b.x, b.y, b.width, b.height = 0, y, 4096, bar
        rt.log('CUTSCENE_LETTERBOX screen h %d bars %d' % (h, bar))
    except Exception as e:
        rt.log('IE_ERR letterbox: %s' % e)

def _lock(on):
    """Party input lock: a full-screen transparent button on top of the UI eats mouse clicks (tpgui, Temple+ only)."""
    try:
        import tpgui
    except ImportError:
        return
    try:
        if _LOCK['w'] is None:
            if not on:
                return
            root = tpgui._add_root_container('ie_cutscene_lock', 4096, 4096)
            if root is None:
                root = tpgui._get_container('ie_cutscene_lock')
            b = tpgui._add_button('ie_cutscene_lock', 'ie_cutscene_lock_btn', 4096, 4096)
            def eat():
                _LOCK['clicks'] += 1
            b.set_click_handler(eat)
            _letterbox(root)
            _LOCK['w'] = root
        if on:
            _LOCK['w'].show(); _LOCK['w'].bring_to_front()
        else:
            _LOCK['w'].hide()
    except Exception as e:
        rt.log('IE_ERR input lock: %s' % e)

def mode(on):
    STATE['cut'] = on and 1 or 0
    STATE['cut_since'] = rt._now()
    if rt.IN_GAME:
        _lock(on)
    rt.log('CUTSCENE_MODE %s' % (on and 'on' or 'off'))

def active():
    if STATE['cut'] and rt._now() - STATE['cut_since'] > 120:     # safety: a cutscene that never ended
        mode(0)
    return bool(STATE['cut'])

_SKIP_IN_DIALOG = ('Wait', 'SmallWait', 'MultiPlayerSync', 'StartCutSceneMode', 'EndCutSceneMode')
_RUN = {'res': None, 'left': 0}     # the running cutscene and its blocks still busy (auto EndCutSceneMode)

def handoff_to_dialogue():
    if STATE['cut'] and not _RUN['res']:
        # An ambient script can use StartCutSceneMode just to bring a speaker into dialogue.
        mode(0)
    elif rt.IN_GAME:
        # A queued scene still has actions to finish; allow the player to answer.
        _lock(0)

def start(res, c):
    name = 'ie_bcs_%s_area' % res.lower()
    try:
        mod = __import__(name)
    except ImportError:
        rt.log('IE_UNSUPPORTED cutscene %s (not converted)' % res); mode(0)
        return None
    kind = getattr(mod, 'KIND', 'scene')
    rt.log('CUTSCENE %s (%d blocks, %s) by %s' % (res, len(mod.BLOCKS), kind, c.ident))
    if kind == 'dialog':
        return _dialog_start(res, c, mod)
    mode(1)
    blocks = []
    party_transfers = set()
    for i, (cond, resps) in enumerate(mod.BLOCKS):
        c2 = rt.Ctx(c.me, c.other, 'cs_%s_%d' % (res.lower(), i), c.area, {})
        c2.party_transfers = party_transfers
        try:
            ok = cond(c2)
        except Exception as e:
            rt.log('IE_ERR cutscene %s #%d: %s' % (res, i, e)); ok = False
        if ok and resps:
            blocks.append((c2, list(resps[0][1])))
    if _RUN.get('res') and STATE['cut']:
        # StartCutScene from inside a running cutscene (IWD2 12cSpn1a -> 12cSpn1b): the parent's remaining actions
        # (camera back, protagonist back, EndCutSceneMode) still run after the child's blocks
        _RUN.setdefault('stack', []).append((_RUN['res'], _RUN['left'], _RUN.get('token')))
    token = object()
    _RUN.update(res=res.lower(), left=max(1, len(blocks)), token=token)
    if not blocks:
        _block_done(res.lower(), token)
    for c2, acts in blocks:
        _run_block(c2, acts + [lambda c, r=res.lower(), t=token: _block_done(r, t)])
    return None

def _block_done(res, token=None):
    """A cutscene block ran its last action. IE scripts end with EndCutSceneMode; many IWD2 ones never do (the next
    dialogue / area script takes over), so the cutscene ends here once every block is through."""
    stack = _RUN.setdefault('stack', [])
    if _RUN['res'] != res or (token is not None and _RUN.get('token') is not token):
        # A parent can finish its own action queue while a child's Wait or
        # dialogue is still outstanding. Its completion belongs to that frame.
        for i in range(len(stack) - 1, -1, -1):
            parent, left, parent_token = stack[i]
            if parent == res and (token is None or token is parent_token):
                stack[i] = (parent, left - 1, parent_token)
                break
        return None
    _RUN['left'] -= 1
    if _RUN['left'] <= 0:
        _RUN.update(res=None, left=0, token=None)
        while stack:
            parent, left, parent_token = stack.pop()
            if left > 0:
                _RUN.update(res=parent, left=left, token=parent_token)
                rt.log('CUTSCENE_END %s (back to %s)' % (res, parent))
                return None
        if STATE['cut']:
            rt.log('CUTSCENE_END %s (all blocks done)' % res); mode(0)
    return None

def _dialog_start(res, c, mod):
    """Dialogue-only cutscene (turn + one dialogue): a plain scripted dialogue start, Co8 style - no cutscene mode,
    letterbox or waits; ToEE's dialogue pans the camera to the speaker itself."""
    for i, (cond, resps) in enumerate(mod.BLOCKS):
        c2 = rt.Ctx(c.me, c.other, 'cs_%s_%d' % (res.lower(), i), c.area, {})
        try:
            if not (cond(c2) and resps):
                continue
            acts = list(resps[0][1])
            if acts:
                acts[0](c2)          # CutSceneId: pick the actor
            for f in acts[1:]:
                src = getattr(f, 'func_code', None) or getattr(f, '__code__', None)
                names = src and src.co_names or ()
                if any(n in names for n in _SKIP_IN_DIALOG):
                    continue
                f(c2)
        except Exception as e:
            rt.log('IE_ERR dialog cutscene %s #%d: %s' % (res, i, e))
    rt.log('CUTSCENE_AS_DIALOG %s' % res)
    return None

def gui(show):
    """HideGUI / UnhideGUI -> the cutscene letterbox (outside cutscene mode too)."""
    if rt.IN_GAME:
        _lock(0 if show and not STATE['cut'] else 1)
    rt.log('CUTSCENE_GUI %s' % (show and 'show' or 'hide'))

def _run_block(c2, acts):
    """Run a cutscene block: a leading CutSceneId picks the actor; the rest joins that actor's action queue."""
    if acts and getattr(acts[0], '__name__', '') == '<lambda>':
        try:
            r = acts[0](c2)       # CutSceneId(...) (sets c2.me / c2.ident) or an ordinary first action
        except Exception as e:
            rt.log('IE_ERR cutscene action: %s' % e); r = None
        acts = acts[1:]
        if r is not None and r is not rt.CONTINUE and isinstance(r, rt._NUM) and r > 0:
            acts = [lambda c, r=r: r] + acts
    pend = rt._queues.get(c2.ident)
    if pend:                      # the actor is still busy with an earlier block: queue behind it
        pend[1].extend(acts); return
    left = rt._busy.get(c2.ident, 0) - rt._now()
    if left > 0 and rt.IN_GAME and acts:
        rt._queues[c2.ident] = (c2, acts)
        game.timeevent_add(rt._resume, (c2.me, c2.other, c2.ident, c2.area, len(acts)), int(left * 1000), 1)
        return
    rt.run_actions(c2, acts)

def cutscene_id(c, obj):
    """CutSceneId(obj): the rest of this block acts as obj."""
    if obj is None:
        rt.log('IE_OBJ_NOT_FOUND CutSceneId'); return None
    c.me = obj
    b = rt._bound.get(rt._key(obj))
    if b:
        c.area = b[1] or c.area
    # the block now runs on obj's own queue (LOCALS of obj; blocks for the same actor queue up)
    c.ident = (b and b[0]) or 'cs_obj_%s' % rt._key(obj)
    rt.log('CUTSCENE_ID %s' % c.ident)
    return None

"""Translate IE enemy/ally allegiance into Temple+ factions without using model templates."""

INANIMATE = 1
PC = 2
ALLY = 4
CONTROLLED = 5
NEUTRAL = 128
ENEMY = 255
PARTY_EA = (PC, 253, 254)  # PC, ARENA_PC (IWD2), CHARMED_PC

# These are converter-owned IDs. 101 is also the existing Shaengarne company
# faction. The two reputation installers allocate their own IDs from 161 up.
ENEMY_FACTION = 101
ALLY_FACTION = 159
TOWN_FACTION = 160
HUMANOID_GENERAL = (1, 5)
# These Ice Temple leaders open in dialogue. Their guards already side with
# them even while the leaders' source allegiance toward the party is neutral.
ICE_TEMPLE_LEADERS = ('41sheri', '41sheri2', '41sheri3', '41cathin', '41cathi2', '41cathi3',
                      '41oria', '41oria2', '41oria3')


def hostility(ea):
    if ea in PARTY_EA or 3 <= ea <= 30:
        return 'friendly'
    if ea >= 200:
        return 'hostile'
    return 'neutral'


def source_ea(spec):
    if spec.get('ea') is not None:
        return spec['ea']
    return {'hostile': ENEMY, 'friendly': ALLY}.get(spec.get('hostility'), NEUTRAL)


def factions(ea, humanoid, resref=''):
    side = hostility(ea)
    if side == 'hostile':
        return [ENEMY_FACTION]
    if side == 'friendly':
        return [ALLY_FACTION]
    if ea == NEUTRAL and resref in ICE_TEMPLE_LEADERS:
        return [ENEMY_FACTION]
    if ea == NEUTRAL and humanoid:
        return [TOWN_FACTION]
    return []


def baked_factions(spec):
    return factions(source_ea(spec), spec.get('source_general') in HUMANOID_GENERAL,
                    spec.get('resref', '').lower())


def matches(ea, requested):
    """EA.IDS range selectors and literal allegiance values."""
    if requested in (0, 126):
        return True
    if requested == 30:
        return hostility(ea) == 'friendly'
    if requested == 31:
        return hostility(ea) != 'friendly'
    if requested == 199:
        return hostility(ea) != 'hostile'
    if requested == 200:
        return hostility(ea) == 'hostile'
    return ea == requested


def _key(npc):
    return 'IE_ALLEGIANCE:' + str(npc.id)


def state(npc):
    import ie_vars
    packed = ie_vars.get(_key(npc))
    if packed:
        return (packed - 1) >> 1, bool((packed - 1) & 1)


def _reputation_factions(npc):
    # Preserve explicit game-side ally grants. They are separate from the
    # creature's source EA and cannot be inferred from its model prototype.
    result = []
    for name in ('ie_targos_reputation', 'ie_kuldahar_reputation'):
        try:
            grant = __import__(name).FACTION
        except ImportError:
            continue
        if npc.faction_has(grant):
            result.append(grant)
    return result


def _write(npc, ea, humanoid, resref=''):
    import ie_vars
    from toee import ONF_KOS, obj_f_npc_faction

    new = factions(ea, humanoid, resref)
    if hostility(ea) == 'hostile':
        npc.npc_flag_set(ONF_KOS)
    else:
        npc.npc_flag_unset(ONF_KOS)
        new.extend(grant for grant in _reputation_factions(npc) if grant not in new)
    if list(npc.factions) != new:
        for i, faction in enumerate(new + [0]):
            npc.obj_set_idx_int(obj_f_npc_faction, i, faction)
    ie_vars.put(_key(npc), ((ea << 1) | int(humanoid)) + 1)


def initialize(npc, spec, existing=False):
    """Use the source EA or a script's persisted change, including after reload."""
    from toee import ONF_KOS

    recorded = state(npc)
    humanoid = spec.get('source_general') in HUMANOID_GENERAL
    ea = source_ea(spec)
    if recorded is not None:
        ea = recorded[0]
    elif existing:
        # Older saves retained the KOS flag but had no stored IE EA. Recover
        # a scripted side change without undoing it on the first map load.
        was_hostile = bool(npc.npc_flags_get() & ONF_KOS)
        if was_hostile != (hostility(ea) == 'hostile'):
            ea = ENEMY if was_hostile else NEUTRAL
    _write(npc, ea, humanoid, spec.get('resref', '').lower())


def change(npc, ea):
    previous = state(npc)
    _write(npc, ea, previous[1] if previous is not None else npc.faction_has(TOWN_FACTION))

"""Allegiance during the Neo-Orog raid on Kuldahar."""
from toee import (game, OLC_NPC, ONF_KOS, Q_Critter_Is_Charmed,
                  obj_f_npc_combat_focus, san_dying)

import ie_vars

try:
    import ie_kuldahar_reputation as reputation
except ImportError:
    reputation = None


AREA = 'AR2100'
RAID = 'AR2100:ie_neo_orog_raid'
RAIDERS = frozenset(('kaorog', 'kaoroge'))
TOWNSPEOPLE = frozenset(('katown1', 'katown2', 'katown3'))
HOSTILITY = frozenset(('AR2100:townie_hostile', 'AR2100:area_hostile',
                       'GLOBAL:kuldahar_alarm', 'GLOBAL:kuldahar_murder'))
CONDITION = 'IE Kuldahar Ally'


def sync_reputation():
    if reputation is None or not game.party:
        return
    leader = game.leader
    eligible = ie_vars.get(RAID) and not any(ie_vars.get(k) for k in HOSTILITY)
    if eligible and not leader.reputation_has(reputation.REPUTATION):
        leader.reputation_add(reputation.REPUTATION)
    elif not eligible and leader.reputation_has(reputation.REPUTATION):
        leader.reputation_remove(reputation.REPUTATION)


def is_ally(npc):
    return (reputation is not None and game.party
            and game.leader.reputation_has(reputation.REPUTATION)
            and npc.faction_has(reputation.FACTION)
            and not (npc.npc_flags_get() & ONF_KOS)
            and not npc.d20_query(Q_Critter_Is_Charmed))


def mark_townsperson(npc):
    if (reputation is None or not npc or npc.npc_flags_get() & ONF_KOS
            or npc.faction_has(reputation.FACTION)):
        return
    if npc.condition_add(CONDITION):
        npc.faction_add(reputation.FACTION)
    # An older save can already have a neutral townsperson focused on a PC.
    # Clear that focus while preserving the NPC's fight against the raiders.
    if is_ally(npc) and npc.obj_get_obj(obj_f_npc_combat_focus) in game.party:
        for member in game.party:
            npc.ai_shitlist_remove(member)
        npc.ai_stop_attacking()


def mark_baked_townspeople():
    import ie_bake_ar2100
    for guid, entry in ie_bake_ar2100.OBJS.items():
        if entry['k'] == 'npc':
            mark_townsperson(game.get_obj_by_id(guid))


def begin_raid():
    if reputation is None or ie_vars.get(RAID):
        return
    ie_vars.put(RAID, 1)
    sync_reputation()
    mark_baked_townspeople()


def area_loaded():
    if reputation is None or not game.party:
        return
    if not (ie_vars.get(RAID) or ie_vars.get('GLOBAL:sprite_is_deadyxunomei')):
        return
    from ie_spawnables import SPECS
    townsfolk_ids = {SPECS[res]['script_id'] for res in TOWNSPEOPLE if res in SPECS}
    raider_ids = {SPECS[res]['script_id'] for res in RAIDERS if res in SPECS}
    # Older saves have the town's spawn marker or raiders in the saved sector.
    npcs = game.obj_list_range(game.leader.location, 1000, OLC_NPC)
    if not ie_vars.get(RAID) and (ie_vars.get('AR2100:#spawn_group_1')
                                or any(npc.scripts[san_dying] in raider_ids for npc in npcs)):
        begin_raid()
    if ie_vars.get(RAID):
        sync_reputation()
        mark_baked_townspeople()
        for npc in npcs:
            if npc.scripts[san_dying] in townsfolk_ids:
                mark_townsperson(npc)

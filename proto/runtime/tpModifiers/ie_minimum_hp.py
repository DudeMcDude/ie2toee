from templeplus.constants import EK_NONE, ET_OnD20PythonQuery, ET_OnTakingDamage2
from templeplus.pymod import PythonModifier
from toee import stat_hp_current


def cap_damage(attachee, args, evt_obj):
    packet = evt_obj.damage_packet
    remaining = attachee.stat_level_get(stat_hp_current) - args.get_arg(0)
    packet.final_damage = min(packet.final_damage, max(0, remaining))
    return 0


def has_floor(attachee, args, evt_obj):
    evt_obj.return_val = 1
    return 0


minimum_hp = PythonModifier('IE Minimum Hit Points', 2)
minimum_hp.AddHook(ET_OnTakingDamage2, EK_NONE, cap_damage, ())
minimum_hp.AddHook(ET_OnD20PythonQuery, 'IE Minimum Hit Points', has_floor, ())

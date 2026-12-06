from templeplus.constants import ET_OnD20PythonQuery
from templeplus.pymod import PythonModifier
from toee import ONF_KOS, Q_Critter_Is_Charmed


def kuldahar_ally(attachee, args, evt_obj):
    import ie_kuldahar
    if ie_kuldahar.is_ally(attachee):
        evt_obj.return_val = 1
    return 0


ally = PythonModifier('IE Kuldahar Ally', 0)
ally.AddHook(ET_OnD20PythonQuery, 'Party Combat Ally', kuldahar_ally, ())
ally.AddHook(ET_OnD20PythonQuery, 'Can Disengage From Party', kuldahar_ally, ())


def captive_ally(attachee, args, evt_obj):
    if not attachee.npc_flags_get() & ONF_KOS and not attachee.d20_query(Q_Critter_Is_Charmed):
        evt_obj.return_val = 1
    return 0


captive = PythonModifier('IE Dragons Eye Captive', 0)
captive.AddHook(ET_OnD20PythonQuery, 'Party Combat Ally', captive_ally, ())
captive.AddHook(ET_OnD20PythonQuery, 'Can Disengage From Party', captive_ally, ())

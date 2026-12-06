from templeplus.constants import EK_NONE, ET_OnD20PythonQuery, ET_OnTakingDamage2
from templeplus.pymod import PythonModifier
from toee import game, ONF_KOS, OPF_OPEN


def leave_initiative(attachee):
    if attachee:
        attachee.npc_flag_unset(ONF_KOS)
        attachee.ai_stop_attacking()
        attachee.remove_from_initiative()


def strike(attachee, args, evt_obj):
    attacker = evt_obj.attack_packet.attacker
    if not attacker or attacker not in game.party:
        return 0
    import ie_runtime as rt
    import ie_doors
    name = ('AR4100_LeftSlide', 'AR4100_RightSlide')[args.get_arg(0)]
    slide = rt.N(rt.Ctx(attachee, attacker, '', 'AR4100'), name)
    if slide and slide.portal_flags_get() & OPF_OPEN:
        ie_doors.script_close(slide)
        rt.log('Stairs extended by a hit on %s' % attachee)
    game.timeevent_add(leave_initiative, (attachee,), 1, 1)
    return 0


def passive_target(attachee, args, evt_obj):
    evt_obj.return_val = 1
    return 0


lever = PythonModifier('IE Ice Stair Lever', 1)
lever.AddHook(ET_OnTakingDamage2, EK_NONE, strike, ())
lever.AddHook(ET_OnD20PythonQuery, 'Combat Practice Target', passive_target, ())
lever.AddHook(ET_OnD20PythonQuery, 'Can Disengage From Party', passive_target, ())

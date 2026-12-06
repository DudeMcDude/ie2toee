"""Regression checks for allegiance transitions and equipped NPC gear."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import ie_bake
import iecodegen
import ie_creatures
import iescript
import toeemob


sys.path.insert(0, str(Path(__file__).with_name('runtime')))
import ie_allegiance
import ie_runtime


class NpcConversionTest(unittest.TestCase):
    def test_ice_temple_dialogues_recognize_a_scout_when_the_leader_is_out_of_sight(self):
        ids = iescript.IdsSet()
        ids['trigger'].add(1, 'See')
        pc_filter = iescript.Obj(filt={'EA': 2})
        call = iescript.Call('See', [pc_filter, 0])
        seeing = Mock(side_effect=lambda ctx, pc, rng: pc == 'scout')
        context = dict(c=object(), T=SimpleNamespace(See=seeing),
                       rt=SimpleNamespace(_party=lambda: ['leader', 'scout']))
        for actor in ('cagedfury', '41oria', '41oria_95', '41oria_96'):
            with self.subTest(actor=actor):
                gen = iecodegen.Gen(ids, actor, 'AR4102')
                call.neg = False
                self.assertTrue(eval(gen.trigger(call), context))
                call.neg = True
                self.assertFalse(eval(gen.trigger(call), context))
        self.assertEqual(iecodegen.Gen(ids, 'other', 'AR4102').trigger(call), 'not T.See(c, F(c, EA=2), 0)')

    def test_enemy_actions_change_sides_without_ordering_an_attack(self):
        pc = Mock()
        ctx = ie_runtime.Ctx(None, pc, 'guard', 'TEST')
        toee = SimpleNamespace(ONF_KOS=1, obj_f_npc_faction=363)
        actions = ie_runtime.A
        with patch.dict(sys.modules, {'toee': toee}), patch.dict(ie_runtime.VARS, clear=True):
            with patch.multiple(ie_runtime, IN_GAME=True, game=SimpleNamespace(leader=pc),
                                obj_t_npc=14, create=True):
                for transition in (actions.Enemy, lambda c: actions.ChangeEnemyAlly(c, c.me, 255)):
                    npc = Mock(id='guard', type=14, factions=[ie_allegiance.TOWN_FACTION])
                    npc.faction_has.return_value = True
                    ctx.me = npc
                    transition(ctx)
                    self.assertEqual(ie_allegiance.state(npc), (255, True))
                    npc.npc_flag_set.assert_called_once_with(toee.ONF_KOS)
                    npc.obj_set_idx_int.assert_any_call(toee.obj_f_npc_faction, 0, ie_allegiance.ENEMY_FACTION)
                    npc.attack.assert_not_called()
                    actions.Attack(ctx, pc)
                    npc.attack.assert_called_once_with(pc)

    def test_converted_gear_keeps_equipment_slots_and_drop_permissions(self):
        converter = ie_creatures.Converter.__new__(ie_creatures.Converter)
        converter.opt = {'gear': 'base'}
        converter.fixed_normal_loot = {}
        effect = object()
        items = {
            'ceremonial': SimpleNamespace(type=67, flags=0, name_id=1, name_unid=1, equip_effects=()),
            'helmet': SimpleNamespace(type=7, flags=4, name_id=2, name_unid=2, equip_effects=()),
            'ability': SimpleNamespace(type=10, flags=0, name_id=-1, name_unid=-1,
                                       equip_effects=(effect,)),
        }
        converter.itm = items.get
        slots = {'armor': 'ceremonial', 'helmet': 'helmet', 'inv1': 'helmet', 'lring': 'ability'}
        creature = SimpleNamespace(effects=[], slots=slots, slot_item_flags={'helmet': 8},
                                   equipped={k: v for k, v in slots.items() if k != 'inv1'},
                                   selected_weapon=1000, rules3e=None)
        effects, gear = converter.effects(creature)
        self.assertEqual(effects, [effect])
        self.assertEqual([(row[0], row[1], row[3]) for row in gear],
                         [('robe', 'ceremonial', True), ('helmet', 'helmet', True),
                          ('inv1', 'helmet', False)])

    def test_baked_no_loot_flag_applies_only_to_the_protected_instance(self):
        baker = ie_bake.Baker.__new__(ie_bake.Baker)
        baker.area, baker.flavour = 'TEST', 'IWD'
        proto = [''] * 62
        proto[1] = 'obj_t_armor'
        baker.protos = {6081: proto}
        baker.items = {'robe': {'p': 6081, 'id': True}}
        baker.mobs, baker.report = [], {'items': 0}
        parent = toeemob.GameObject(14, 14000, toeemob.permanent_id())
        for protected in (True, False):
            item = baker.item((int(protected),), 6081, 'robe', parent,
                              200 + ie_bake.WEAR_SLOT['robe'], 0, 0, no_loot=protected)
            restored = toeemob.read_mob(toeemob.write_mob(item))
            self.assertEqual(restored.proto_num, 6081)
            self.assertEqual(restored.get('item_inv_location'), 212)
            self.assertEqual(bool(restored.get('item_flags') & 0x1000000), protected)


if __name__ == '__main__':
    unittest.main()

"""IWD2 random-treasure tokens and nameless creature weapons (001d*)."""
import os, sys, tempfile, shutil

IE = os.environ.get('IWD2_DIR', '/workspace/iwd2-data')
TOEE = os.environ.get('TOEE_DIR', '/home/box/games/ToEE')
fails = []

def check(name, cond):
    if cond:
        print('PASS', name)
    else:
        print('FAIL', name)
        fails.append(name)

if not (os.path.exists(os.path.join(IE, 'CHITIN.KEY')) or os.path.exists(os.path.join(IE, 'chitin.key'))):
    print('SKIP item mapping (no IWD2 install at %s; set IWD2_DIR)' % IE)
    sys.exit(0)
if not os.path.isdir(TOEE):
    print('SKIP item mapping (no ToEE install at %s; set TOEE_DIR)' % TOEE)
    sys.exit(0)

import ie_items, iefs

g = iefs.IEGame(IE)
m = ie_items.ItemMapper(g, TOEE)

check('00rtave2 resolves to the first concrete rt_norm item', m.resolve_rt('00rtave2') == '00sper01')
check('00rtgob1 skips leading No_Drop cells', m.resolve_rt('00ax1h11') == '00ax1h11' and m.resolve_rt('00rtgob1') == '00ax1h11')
check('a real item is not treated as a treasure table', m.resolve_rt('00sper01') == '00sper01')

e = m.map('00rtave2')
spear = m.map('00sper01')
check('00rtave2 maps to the spear proto, not generic rope 12011',
      e.get('proto') == spear.get('proto') and e.get('proto') not in (None, 12011))
check('00rtave2 is annotated as an rt token', e.get('rt_token') == '00rtave2' and e.get('res') == '00sper01')
check('00rtave2 inherits the spear label', e.get('label') == spear.get('label') and e.get('label') not in ('', '?', '00rtave2'))

claw = m.map('001d4s')
check('001d4s is a creature-weapon stand-in, not generic rope',
      claw.get('kind') == 'weapon' and claw.get('proto') not in (None, 12011) and claw.get('label') not in ('', '?', '001d4s'))
# names + icons go through convert() without baking BAMs
tmp = tempfile.mkdtemp(prefix='ie2toee-items-')
entries, _cons, _sto = ie_items.convert(g, tmp, TOEE, stores=['10guthe'], icons=False, log=lambda *a, **k: None)
check('Guthewulfe sells the converted Targos stock', bool(_sto['10guthe']['items']))
# 00rtave2 should be named like the spear, not the token resref
n_tok = entries['00rtave2'].get('name')
n_sp = entries['00sper01'].get('name')
# names are mes ids; the strings live in ie2toee_items.mes
mes = os.path.join(tmp, 'modules', 'ToEE', 'mes', 'description', 'ie2toee_items.mes')
names = {}
import re
for mm in re.finditer(r'\{(\d+)\}\s*\{([^}]*)\}', open(mes, encoding='latin-1').read()):
    names[int(mm.group(1))] = mm.group(2)
check('00rtave2 inventory name is the spear, not the token resref',
      names.get(n_tok) and names[n_tok].lower() != '00rtave2' and names[n_tok] == names.get(n_sp))
n_claw = entries['001d4s'].get('name')
check('001d4s inventory name is the stand-in label, not the resref',
      names.get(n_claw) and '001d' not in names[n_claw].lower() and names[n_claw] == claw.get('label'))
check('001d4s item-map entry is no_loot', bool(entries['001d4s'].get('no_loot')))
check('001d4s ITEMS entry carries Temple+ OIF_NO_LOOT (0x1000000)', entries['001d4s'].get('oif') == 0x1000000)
check('resolved spear is not marked no_loot', not entries['00sper01'].get('no_loot') and not entries['00rtave2'].get('no_loot'))
# a few more dice-named creature weapons
for ref in ('001d10s', '001d6s', '001d20s'):
    ev = m.map(ref)
    check(ref + ' is not generic rope 12011 and has a real label',
          ev.get('proto') not in (None, 12011) and ev.get('label') not in ('', '?', ref))
    nid = entries[ref].get('name')
    check(ref + ' name is not the resref', names.get(nid) and names[nid].lower() != ref.lower())

# The flag written onto item instances is Temple+ OIF_NO_LOOT, not only the converter marker.
import ie_bake
check('ie_bake.OIF_NO_LOOT is the Temple+ constant 0x1000000', ie_bake.OIF_NO_LOOT == 0x1000000)
check('OIF[NO_LOOT] matches the Temple+ bit', ie_bake.OIF['NO_LOOT'] == 0x1000000)
flags = ie_bake.item_instance_flags(0, {'nl': True, 'oif': 0x1000000, 'id': 1}, is_weapon=True)
check('baked 001d* instance flags include OIF_NO_LOOT', flags & ie_bake.OIF_NO_LOOT == 0x1000000)
check('baked 001d* instance flags keep other bits (IDENTIFIED, DRAW_WHEN_PARENTED)',
      flags & ie_bake.OIF['IDENTIFIED'] and flags & ie_bake.OIF['DRAW_WHEN_PARENTED'])
check('a normal loot item does not get OIF_NO_LOOT',
      ie_bake.item_instance_flags(0, {'id': 1}, no_loot=False) & ie_bake.OIF_NO_LOOT == 0)
check('creature-spec no_loot=True is enough to set the instance flag',
      ie_bake.item_instance_flags(0, no_loot=True) == 0x1000000)

shutil.rmtree(tmp, ignore_errors=True)
print('%d failed' % len(fails) if fails else 'all passed')
sys.exit(1 if fails else 0)

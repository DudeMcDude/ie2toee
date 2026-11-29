"""IWD2 warehouse kegs: smashable critters with no portrait, no default PC clothes, empty when empty."""
import os, sys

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
    print('SKIP keg conversion (no IWD2 install at %s; set IWD2_DIR)' % IE)
    sys.exit(0)
if not os.path.isdir(TOEE):
    print('SKIP keg conversion (no ToEE install at %s; set TOEE_DIR)' % TOEE)
    sys.exit(0)

import iefs, iecre, ieformats, ie_creatures, toeedata

g = iefs.IEGame(IE)
cv = ie_creatures.Converter(g, ie_creatures.ToEEIndex(toeedata.ToEEData(TOEE)))
actors = ieformats.Are(g.read('AR1001', 'are')).actors
kegs = []
for actor in actors:
    cre = iecre.Cre(actor['embedded_cre'] or g.read(actor['cre'], 'cre'), actor['cre'])
    if not (cre.resref or actor.get('cre') or '').lower().startswith('10keg'):
        continue
    spec = cv.convert(cre, actor)
    kegs.append((actor, cre, spec))

check('AR1001 has 13 kegs', len(kegs) == 13)
for actor, cre, spec in kegs:
    who = '%s/%s' % (cre.resref, actor.get('name') or actor.get('actor') or '')
    check(who + ' stays a smashable critter (family keg)', spec.get('family') == 'keg' and spec.get('status') != 'no_model')
    check(who + ' portrait is 0 (no generic NPC face)', spec.get('portrait') == 0)
    kinds = [i.get('ie_type') or '' for i in spec.get('items') or []]
    protos = [i.get('proto') for i in spec.get('items') or []]
    check(who + ' has no default armor or boots',
          not any(t.endswith('(default)') for t in kinds) and 6142 not in protos and 6011 not in protos)
    if cre.resref.lower() == '10keg2e':
        check(who + ' is empty', not (spec.get('items') or []))
    elif cre.resref.lower() == '10keg2':
        loot = spec.get('items') or []
        check(who + ' has exactly one inventory item', len(loot) == 1)
        if loot:
            it = loot[0]
            check(who + ' loot is a real item, not generic rope 12011',
                  it.get('proto') not in (None, 12011) and (it.get('res') or '').lower() != '00rtave2')
            check(who + ' loot comes from the 00rtave2 token',
                  (it.get('rt_token') or it.get('weapon_token') or '').lower() == '00rtave2')

print('%d failed' % len(fails) if fails else 'all passed')
sys.exit(1 if fails else 0)

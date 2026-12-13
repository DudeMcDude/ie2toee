#!/usr/bin/env python3
"""Collect the travel regions and entrances of the converted areas into ie_travel_data.py (runtime/ie_travel.py reads it).

  python ie_exits.py <workdir> --area AR1000:5900 --area AR1001:5901 ... --out <dir>/ie_travel_data.py

<workdir> holds the <AREA>_objects.json files written by ie2toee.py. For every converted area the data holds the
map id, its travel regions (polygon in ToEE tile coordinates, destination area + entrance) and its entrances (the
arrival tile: ie2toee moved it onto walkable ground). Exits whose destination area is not converted are listed
(stdout) and flagged "dest_map: 0" so the runtime shows the one-time "not in the preview" note for them.
Output is Python 2.7-compatible (it is imported inside Temple+) and derived from the player's own install.
"""
import argparse, json, os, sys
from ie_world_routes import CHAPTER3, ICE_TEMPLE, SHAENGARNE


def collect(workdir, areas, text=None, game=None):
    """areas: {AREA: map_id}; text: strref -> str (info point texts). Returns (data dict, [problem strings])."""
    data, problems = {}, []
    ids = None
    for area, mid in sorted(areas.items()):
        o = json.load(open(os.path.join(workdir, area + '_objects.json')))
        ents = {}
        for e in o['entrances']:
            au, av = e.get('arrival') or [int(e['toee'][0]), int(e['toee'][1])]
            ents[e['name'].upper()] = [au, av, e.get('orient', 0)]
        regs, infos, triggers = [], [], []
        for r in o['regions']:
            if area.startswith('I2') and area[2:] in SHAENGARNE + ICE_TEMPLE + CHAPTER3 and r['type'] != 'travel' and r.get('script') and game and game.exists(r['script'], 'bcs'):
                trigger = dict(name=r['name'], poly=r['poly'], module='ie_bcs_%s_area' % r['script'].lower())
                if r.get('launch') and any(r['launch']):
                    trigger['launch'] = r['launch']
                if r['type'] == 'info' and r['poly']:
                    import iescript
                    if ids is None:
                        ids = iescript.IdsSet(game)
                    script = iescript.Bcs(game.read(r['script'], 'bcs'), ids, r['script'])
                    if any(t.name.lower() == 'clicked' for ts, _ in script.blocks for t in ts):
                        trigger['clickable'] = True
                        if r.get('bounds'):
                            x0, y0, x1, y1 = r['bounds']
                            trigger['center'] = [(x0+x1)//2, (y0+y1)//2]
                if area[2:] in ICE_TEMPLE:
                    trigger['active_at_start'] = int(not (r.get('flags', 0) & 256))
                if r['type'] == 'trap' and r.get('trapped') and not r.get('flags', 0) & 2:
                    trigger['one_shot'] = True
                triggers.append(trigger)
            if r['type'] == 'info' and text and r.get('info') not in (None, 0, 0xFFFFFFFF):
                t = text(r['info'])
                if t and not t.startswith('[strref'):
                    infos.append(dict(name=r['name'], poly=[[round(float(x), 2), round(float(y), 2)] for x, y in r['poly']],
                                      text=t))
                continue
            if r['type'] != 'travel' or not r.get('dest_area'):
                continue
            dest = o.get('name_prefix', '') + r['dest_area'].upper()
            r_ent = (r.get('dest_entrance') or '').upper()
            extra = dict((k, r[k]) for k in ('anchor',) if r.get(k))
            if area[2:] in ICE_TEMPLE:
                extra['active_at_start'] = int(not (r.get('flags', 0) & 256))
            if area == 'I2AR4001' and dest == 'I2AR4000':
                extra['checkpoint_exit'] = 1
                extra['active_at_start'] = 1
            if area == 'I2AR4100' and dest == 'I2AR5000':
                # Reconcile this new exit even when loading an older saved sector.
                extra['checkpoint_exit'] = 1
                extra['behind_door'] = 'AR4100_ICEWALL'
            regs.append(dict(extra, name=r['name'], poly=[[round(float(x), 2), round(float(y), 2)] for x, y in r['poly']],
                             dest_area=dest, dest_entrance=r_ent))
        data[area] = dict(map=mid, entrances=ents, regions=regs, infos=infos, triggers=triggers)
    for area, d in sorted(data.items()):
        for r in d['regions']:
            dst = data.get(r['dest_area'])
            if dst is None:
                problems.append('%s %s -> %s: destination area not converted' % (area, r['name'], r['dest_area']))
                r['dest_map'] = 0
            elif r['dest_entrance'] not in dst['entrances']:
                problems.append('%s %s -> %s: destination has no entrance %s' % (area, r['name'], r['dest_area'], r['dest_entrance']))
                r['dest_map'] = 0
            else:
                r['dest_map'] = dst['map']
    return data, problems


def write(data, path):
    import ie_exiticons
    ie_exiticons.build(data)  # records native jump IDs for script-controlled exits
    with open(path, 'w') as f:
        f.write("# generated by ie_exits.py from the player's own IE install - do not distribute\n")
        f.write('# AREAS[area] = {map, entrances {name: [tile u, tile v, orient]}, regions [{name, poly, dest_area, dest_entrance, dest_map}]}\n')
        f.write('AREAS = ' + repr(json.loads(json.dumps(data))).replace('true', '1') + '\n')
        f.write('BY_MAP = dict([(a["map"], n) for n, a in AREAS.items()])\n')


def write_info_regions(data, outdir):
    """rules/info_regions/<map id>.json for the Temple+ info region system: clickable regions whose text is shown on a
    click (IE info points). Coordinates: continuous tile units (tile x + 0.5 + off_x / 28.28...). Text comes from the
    player's own dialog.tlk: generated module data, never committed."""
    os.makedirs(outdir, exist_ok=True); n = 0
    for area, d in sorted(data.items()):
        regs = [dict(id=k, name=r['name'], poly=r['poly'], text=r['text']) for k, r in enumerate(d.get('infos') or ())]
        by_name = {r['name']: r for r in regs}
        for trigger in d.get('triggers', ()):
            if trigger.get('clickable'):
                name = trigger['name']
                if name not in by_name:
                    by_name[name] = dict(id=len(regs), name=name, poly=trigger['poly'], text='')
                    regs.append(by_name[name])
                by_name[name]['scripted'] = True
        if regs:
            json.dump({'area': area, 'map': d['map'], 'regions': regs}, open(os.path.join(outdir, '%d.json' % d['map']), 'w'), indent=0)
            n += len(regs)
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('workdir')
    ap.add_argument('--area', action='append', required=True, help='AREA:map_id (repeat)')
    ap.add_argument('--out', required=True)
    ap.add_argument('--info-regions', help='also write <dir>/<map id>.json (module rules/info_regions) for the Temple+ info region system')
    ap.add_argument('--ie', help='IE install (dialog.tlk for the info point texts)')
    a = ap.parse_args()
    text = None
    if a.ie:
        import iescript as S
        p = S.find_tlk(a.ie)
        text = S.StrrefText(S.Tlk.load(p)) if p else None
    areas = {x.split(':')[0].upper(): int(x.split(':')[1]) for x in a.area}
    import iefs
    game = iefs.IEGame(a.ie) if a.ie else None
    data, problems = collect(a.workdir, areas, text, game)
    if game:
        from ie_world_routes import add_world_routes
        add_world_routes(data, game)
    write(data, a.out)
    if a.info_regions:
        print('ie_exits: %d info regions -> %s' % (write_info_regions(data, a.info_regions), a.info_regions))
    n = sum(len(d['regions']) for d in data.values())
    print('ie_exits: %d areas, %d travel regions, %d info points -> %s' % (len(data), n, sum(len(d['infos']) for d in data.values()), a.out))
    for p in problems:
        print('  exit not usable: ' + p)
    return 0


if __name__ == '__main__':
    sys.exit(main())

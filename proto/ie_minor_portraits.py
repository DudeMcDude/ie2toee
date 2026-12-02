"""Apply the ten-spoken-line cutoff to the large IE dialogue portrait only."""
import json
import re
import runpy
import sys
from collections import defaultdict
from pathlib import Path

import iefs
import ieformats
import iescript
from ie_creatures import PORTRAITS
from iecre import Cre

PEOPLE = {'HUMAN', 'ELF', 'HALF_ELF', 'HALFELF', 'DWARF', 'GNOME', 'HALFLING',
          'HALFORC', 'HALF_ORC', 'DROW'}
# The four rescued Dragon's Eye adventurers use GOBLIN in their original CREs.
ADVENTURERS = {'cknight', 'iquinva', 'rcopper', 'mwater'}


def minor_dialogues(install, work, report):
    game = iefs.IEGame(str(install))
    tlk = iescript.Tlk.load(iescript.find_tlk(str(install)))
    actors = json.loads(report.read_text(encoding='utf-8'))['actors']
    dlg_by_id = {a['script_id']: a['dlg'].lower() for a in actors if a.get('dlg')}
    speakers = []
    for path in sorted(work.glob('cre*/AR*_creatures.json')):
        for s in json.loads(path.read_text(encoding='utf-8'))['creatures']:
            sid = s.get('script_id')
            ref = s['resref']
            if sid in dlg_by_id and (s.get('ie', {}).get('race') in PEOPLE or ref in ADVENTURERS):
                speakers.append((sid, ref, s['name_strref']))

    spawns = work / 'spawnables' / 'ie_spawnables.py'
    if spawns.exists():
        races = iescript.IdsSet(game)['race']
        for ref, spec in runpy.run_path(str(spawns))['SPECS'].items():
            sid = spec.get('script_id')
            if sid in dlg_by_id:
                cre = Cre(game.read(ref, 'cre'), ref)
                if races.name(cre.race) in PEOPLE or ref in ADVENTURERS:
                    speakers.append((sid, ref, cre.name_strref))

    dialogs_per_ref = defaultdict(set)
    for sid, ref, _ in speakers:
        dialogs_per_ref[ref].add(dlg_by_id[sid])
    lines = {}
    branching = set()
    totals = defaultdict(set)
    conversations = set()

    def count_dialogue(key, dlg):
        if dlg not in lines:
            source = iescript.Dlg(game.read(dlg, 'dlg'), dlg)
            spoken = (re.sub(r'\[[^\]]*\]', '', tlk.get(s['text']) or '') for s in source.states)
            lines[dlg] = {' '.join(line.split()) for line in spoken} - {''}
            if any(not t['end'] or any(t[k] is not None for k in ('text', 'action', 'journal'))
                   for t in source.transitions):
                branching.add(dlg)
        totals[key].update(lines[dlg])
        if dlg in branching:
            conversations.add(key)

    identity = {}
    for sid, ref, name in speakers:
        dlg = dlg_by_id[sid]
        if not game.find(dlg, 'dlg'):
            continue
        # Some templates play multiple roles, e.g. Sheemish and ordinary
        # captive children. Their placed dialogue identifies the actual role.
        key = (name, PORTRAITS.get(ref, ref)) if len(dialogs_per_ref[ref]) == 1 else (ref, dlg)
        count_dialogue(key, dlg)
        identity[sid] = key

    # A recurring named NPC can have a brief cameo in the converted areas.
    # Count their other original appearances, including area dialogue overrides.
    def minor(key):
        # A bank of independent, one-line greetings still plays as one bark.
        return len(totals[key]) < 10 or key not in conversations

    wanted = {key for key in totals if isinstance(key[1], int) and minor(key)}
    wanted_art = {art for _, art in wanted}
    aliases = {}
    for ref, art in PORTRAITS.items():
        if art not in wanted_art or len(dialogs_per_ref[ref]) > 1 or not game.find(ref, 'cre'):
            continue
        try:
            cre = Cre(game.read(ref, 'cre'), ref)
        except FileNotFoundError:  # optional later chapter on an uninstalled CD
            continue
        key = (cre.name_strref, art)
        if key in wanted:
            aliases[ref] = key
            if cre.dialog and game.find(cre.dialog, 'dlg'):
                count_dialogue(key, cre.dialog.lower())
    if aliases:
        for area in game.list('are'):
            try:
                actors = ieformats.Are(game.read(area, 'are')).actors
            except FileNotFoundError:
                continue
            for actor in actors:
                key = aliases.get(actor['cre'].lower())
                dlg = actor['dialog'].lower()
                if key and minor(key) and dlg and game.find(dlg, 'dlg'):
                    count_dialogue(key, dlg)
    return {str(sid) for sid, key in identity.items() if minor(key)}


def apply_skin(module, minor):
    root = module / 'art/interface/dialog_ie'
    path = root / 'skins.json'
    selection = json.loads(path.read_text(encoding='utf-8'))
    dialogs = selection.setdefault('dialogs', {})
    # Restore the earlier selection before recalculating. This also handles
    # a new dialogue, a revised script ID, or a character gaining more lines.
    previous = selection.pop('minor_portrait_overrides', {})
    for sid, original in previous.items():
        if dialogs.get(sid, '').endswith('_minor'):
            if original is None:
                dialogs.pop(sid)
            else:
                dialogs[sid] = original
    changed = {}
    layouts = {}
    for sid in sorted(minor, key=int):
        skin = dialogs.get(sid, selection.get('default', ''))
        if not skin:
            continue
        if skin not in layouts:
            base = json.loads((root/skin/'skin.json').read_text(encoding='utf-8'))
            base.pop('portrait', None)
            name = skin + '_minor'
            directory = root / name
            directory.mkdir(exist_ok=True)
            (directory/'skin.json').write_text(json.dumps(base, indent=1), encoding='utf-8')
            layouts[skin] = name
        changed[sid] = dialogs.get(sid)
        dialogs[sid] = layouts[skin]
    selection['minor_portrait_overrides'] = changed
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(selection, indent=1), encoding='utf-8')
    tmp.replace(path)


if __name__ == '__main__':
    install, work, report, *modules = map(Path, sys.argv[1:])
    minor = minor_dialogues(install, work, report)
    for module in modules:
        apply_skin(module, minor)
    print('Large dialogue portrait disabled for %d converted speaker entries.' % len(minor))

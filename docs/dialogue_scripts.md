# Dialogue and scripts: IE DLG / BCS / TLK -> Temple+

Status: pilot. Works on classic IWD data; built to also read IWD:EE installs (see "Classic vs Enhanced Edition").
Same rule as the map converter: it runs on the player's machine, reads their own install, and writes the result
into their own ToEE module. The repository holds code only. Text, script logic, resource names and the generated
files are derived from the game and are never committed or distributed.

## Pieces

| file | role |
|---|---|
| `proto/iescript.py` | parsers written from the IESDP format pages: TLK V1, IDS, DLG V1.0, compiled BCS, and the text trigger/action syntax found inside DLG files. All of them produce one common AST (`Call`, `Obj`, `Sym`, `Point`) |
| `proto/ie_inventory.py` | counts which triggers, actions and object functions an install uses (BCS and DLG separately), so the runtime covers the common ones first |
| `proto/iecodegen.py` | AST -> Python 2.7 expressions that only call `ie_runtime`; resolves IDS symbols at convert time and collects variable names and strrefs |
| `proto/ie_dialogue.py` | converter CLI: DLG -> ToEE `.dlg` plus a per-NPC script, BCS -> `ie_bcs_<res>.py`, variable slot table, string table, area map table |
| `proto/runtime/ie_runtime.py` | the shared in-game library: variables, timers, triggers `T.*`, actions `A.*`, object resolution, action queue, script rounds |
| `proto/ingame_dialogue_probe.py` | developer probe: spawns converted NPCs on a test map, starts conversations, presses keys, runs area and creature scripts |

## Usage (player side)

```
python3 proto/ie_dialogue.py <IE install> <out> \
    --actor IDENT:AREA:SCRIPT_ID[:DLG][:BCS,BCS...]      # one per NPC
    --area-script AREA:BCS                               # area scripts
    --area-map AREA:TOEE_MAP[:canvas_x,canvas_y]         # for LeaveAreaLUA / coordinates (from <AREA>_objects.json)
    [--tlk path/dialog.tlk | --lang en_US] [--fallback opcodes.json]
```

Copy `<out>/modules/ToEE/{dlg,scr}` and `ie_runtime.py` into the module. Script discovery runs before the module
folder is mounted, so a loose test install must put them in `modules/<Module>_core/` (or pack them into the module
DAT). Any `SCRIPT_ID` works (tested 993, 5000 and 12345 as `san_dialog`/heartbeat from `modules/ToEE_core/scr`).
If the files are in a folder that isn't mounted yet at discovery (e.g. loose `modules/ToEE/scr`), the engine logs
`Script: cache_add: ERROR: Failed to build script name: <id>` and the NPC does nothing; that message means
"script file not found", for any id, not an id limit.

## Mapping

### DLG -> ToEE dialogue

* Line numbers: state *i* becomes NPC line `(i+1)*stride`, and its transitions become the PC lines that follow it.
  `stride` is 10, or 100 when a state has more than 8 transitions. Dialogues reached through a transition into
  another DLG get appended with a +20000 base each. The speaker change is not modelled yet and gets logged in the
  report.
* NPC text uses the male/female ToEE fields. IE tokens become ToEE tokens: `<CHARNAME>`/`<GABBER>` -> `@pcname@`,
  and gendered tokens (`<PRO_HESHE>`, `<SIRMAAM>`, `<LADYLORD>`...) are expanded per gender field. Braces are
  escaped.
* A transition with no text becomes `[Continue]`, or `[End dialogue]` when it ends the dialogue. A state with no
  transitions gets an `[End dialogue]` line.
* Transition trigger -> ToEE `test` field `ie_c<line>(npc, pc)`. Transition action plus journal ->
  `effect` field `ie_a<line>(npc, pc)`. Both are generated functions in the NPC's script that call
  `rt.dlg_cond` / `rt.dlg_do`.
* Entry state: `san_dialog` calls `rt.dlg_start`. It checks the triggered states **in state-trigger-table order**
  (the order the IE engine uses, which differs from state order) and opens the first one that passes. If no
  triggered state passes, it falls back to the first untriggered root state. NumTimesTalkedTo counts up when the
  dialogue starts.
* The text comes from the player's TLK at convert time. With no TLK available, lines read `[strref N]`, so structure
  and logic can still be tested.

### BCS -> Python

* `ie_bcs_<res>.py` holds `BLOCKS = [(condition, [(weight, [actions])])]`. `rt.run_script` runs the IE script round:
  it evaluates the blocks top-down, runs one weighted-random response of the first true block, and only keeps
  evaluating when that response ends in `Continue()`. `OR(n)` groups are honoured.
* Creature scripts: the NPC's ToEE script (`py<id>ie_<ident>.py`) imports its BCS modules in IE priority order and
  ticks them from `san_heartbeat` (throttled to one round per second). Order (GemRB): override, the IWD2 ARE actor
  "area" slot (V9.1 actor +0x90, e.g. 1000THMV / 12PHASPN / 12ATKHID), specifics, class, race, general, default.
  Hidden (OF_OFF) critters get no engine heartbeat; `ie_bakert.hidden_tick` runs the scripts of hidden non-hostile
  critters, and of hidden hostile ones only when a script is written for the hidden state (CreatureHidden /
  StartCutScene). `ChangeCurrentScript("")` drops the running script for that actor. `san_first_heartbeat` sets `OnCreation`.
  `san_dying` -> `Die`, `san_enter_combat`/`san_start_combat` -> `AttackedBy`. These are event triggers that the
  next round consumes (`AttackedBy`/`HitBy` last one round).
* Combat rounds:
  * While turn-based combat is active, the heartbeat no longer runs creature scripts.
  * `san_start_combat` runs one round per turn of the creature (`rt.combat_round`). Spell and Attack are
    feasibility-checked against the engine (slots, range, LOS, path, components, target state).
  * A block whose action is not feasible falls through to the next one.
  * The chosen action becomes that turn's Temple+ strategy, ending in `stop`. With no feasible block, the converted
    static strategy is the fallback.
  * Hostile creatures defer Spell and Attack responses until their first round.
  * Details: [spells.md, Combat rounds](spells.md#combat-rounds-san_start_combat).
* Area scripts: IWD2 runs `<AREA>.BCS` when the ARE header names none (GemRB ForceAreaScript; AR1200, AR1201).
  Driven by `rt.loop(holder, 'area_<AREA>', AREA, [module])`, a real-time time event. In the pilot the
  holder is the party leader. For release, the converter should place an invisible holder object per map with a
  `san_heartbeat`.
* Action queue: actions run in order. Actions that take time (`Wait`, `MoveToPoint`, `AttackOneRound`...) return a
  duration, and the rest of the response resumes after it. While an actor is busy, its script rounds are skipped
  unless an event is pending (a simplification of IE interruption rules).
* Object references: `O(c, 'Myself' | 'Player1' | 'Protagonist' | 'LastTalkedToBy' | 'NearestEnemyOf', inner)`,
  `N(c, "scriptname")`, and `F(c, EA=...)` filters (only EA is honoured so far). Compiled BCS objects store the
  identifier chain innermost-first; the parser flips it to the text order.

### Allegiance and combat

`Enemy()` and `ChangeEnemyAlly(..., ENEMY)` set the source EA, faction, and
Temple+ KOS state. Area-wide team flags can update these even across locked
doors. Let target detection happen separately. Use the source's explicit
`Attack()` to order an attack. Temple+'s Python attack call against a party
member provokes the NPC against the player-controlled party, so calling it
from an allegiance action can give a blocked actor a party target.

When a hostile creature is summoned during combat, a forced attack requires a
party target the summon can see. Otherwise the summon can acquire a target
through normal AI. On a fresh visit, exercise closed-door and open-door
encounters separately. Log the actor's EA, KOS, target, and initiative entry.
Use an older save as a separate check because it can already contain a target.
See [map alert distances](map-alerts.md) for the engine searches involved.

For encounter completion, an enemy filter in `Dead()` can succeed when
no matching actor remains. An area script can also count a named ARE
placement when the visit's difficulty mask excludes every matching copy.
A missing name by itself is insufficient. Test the warehouse at the
lowest tier so the named goblins omitted on that visit cannot block the clear.
The source bridge script names `GTH05_14` even though AR2102 has no such
placement. Its clear check has a specific compatibility rule for that name.

### Variables, timers

* GLOBAL, LOCALS (per IE identity), `<AREA>` and `MYAREA` variables (and timers) live in one dict,
  `runtime/ie_vars.py`, keyed `GLOBAL:name`, `<AREA>:name`, `LOCALS:<ident>:name` (no slot table, no limit).
  It is saved as `<save>.iev` (plain JSON) next to each save archive by Temple+'s `post_save` hook and read back by
  its `load` hook; `scr/tpModifiers/ie_varhooks.py` chains both at startup and keeps any previous (Co8) hook.
  A token in `game.global_vars[992]` makes a new game, or a save without its `.iev`, start with an empty dict.
  `game.global_vars` keeps only engine-side flags: 990 intro played, 991 new-game globals set, 992 the token.
* Timers keep their expiry time on a script clock. That clock is game time, plus real time while the Temple+ game
  clock stands still (outside combat, rest and travel the ToEE clock is frozen; the IE clock always runs). An unset
  timer counts as expired, as in the IE.
* Death variables: a dying creature does what the IE engine does (GemRB `Actor::Die`): GLOBAL
  `SPRITE_IS_DEAD<script name>` += 1 (IWD2: `_DEAD<script name>`, when a converted script reads it) and
  `<script name>_DEAD` = 1. The script name is the ARE actor name (IWD and IWD2 copy it over the CRE's), so the four
  `EHBEETLE` actors count up together; a spawn answers to its CRE / INI script name. Scripted creatures set them from
  their `san_dying` (`ie_runtime.event`), baked creatures without IE scripts from the generic baked script
  (`ie_bakert.died`). Apsel's wolf quest reads `Global("SPRITE_IS_DEADEHWolf","GLOBAL",1)`. Test:
  `python3 proto/test_deathvars.py`.

### Unsupported things

Unknown or unimplemented triggers log `IE_UNSUPPORTED trigger X -> False`. Actions log `IE_UNSUPPORTED action X`
and continue. Nothing raises into the game.

## Implemented so far (runtime)

Triggers: Global/GlobalGT/GlobalLT, BitGlobal, GlobalTimerExpired/NotExpired, TimerActive/Expired,
NumTimesTalkedTo/GT/LT, True/False, OnCreation, AttackedBy, HitBy, Die, Entered, Opened, Unlocked, Exists, Dead, See,
LOS, Range, Allegiance, HP/HPGT/HPLT, HPPercentLT/GT, PartyGoldGT/LT, PartyHasItem, HasItem, Gender, Race,
Class/ClassEx, Alignment, CheckStat/GT/LT (ability scores), NearLocation, NearSavedLocation.

The lower Ice Temple altar and Oria check which party member is visible
before starting their dialogue. Their converted `See([PC])` checks the whole
party so a scout can speak while Player1 is still outside the room.
`proto/test_npc_conversion.py` covers this selector and its negation.

The Battle Square entry lever uses `IsPlayerNumber(LastTrigger, slot)` to
choose the character who will fight. The runtime compares the click's actor
with the corresponding one-based party slot. The script regression suite
checks the second party member and invalid slots.
The referee records the recipient using `SetMyTarget`. The save sidecar
stores actor and target IDs so `MyTarget` still resolves when a save is
reopened during the arena sequence. `SPWI084` is a translucency effect.
Applying it no longer defers the referee's setup to a combat turn.
After the entry switch selects a contestant, the door runtime polls the
pending state until the original script starts the arena. The referee uses
his between-round staging jump if he cannot walk to the same board point.

The lower Ice Temple's three realm switches opt into Temple+'s portal-use
action with `OPF_COMBAT_USE`. In initiative the action costs one move and
passes its performer to `san_use`. The door runtime applies the new switch
position before sending `Clicked` and, on opening, `Opened` to the translated
script. It records the position immediately so the poll processes each use once.

Oria's equipped scene item sets a minimum of 1 HP. The conversion keeps
that floor through the native damage dispatcher so her 90 percent HP trigger
can fire. The encounter script still controls temporary invulnerability.

Actions: Continue, NoAction, MultiPlayerSync, SetGlobal, IncrementGlobal, BitGlobal, SetGlobalTimer,
StartTimer/StartRandomTimer, SetNumTimesTalkedTo, Wait/SmallWait, SetDialogueRange, ClearAllActions, ActionOverride,
Dialog/StartDialog/StartDialogNoSet, StartStore (ToEE barter), Enemy, Attack, AttackOneRound, EscapeArea,
DestroySelf, AddXPVar/AddexperienceParty, GiveItem, GiveItemCreate, TakePartyItem, TakePartyGold, GiveGoldForce,
FloatMessage/DisplayString/DisplayStringHead, Face, FaceObject, MoveToPoint, MoveToObject, CutSceneId,
Start/EndCutSceneMode (logged), StartMovie (logged), HideCreature, ChangeEnemyAlly, LeaveAreaLUA/LeaveArea,
ReturnToSavedLocation.

Spells (Spell, ForceSpell, ReallyForceSpell, ApplySpell, HaveSpell and the *Point forms) are in
[spells.md](spells.md).

Not done yet: RemoveSpell, cutscenes, stores' contents, journal/quest UI,
item mapping data (`ie_items.py`: IE resref -> ToEE proto, guidance data), creature stats (CRE -> ToEE proto),
interjections and speaker changes, and IE interrupt semantics.

## Classic vs Enhanced Edition

* **TLK:** `find_tlk()` checks `<root>/dialog.tlk` (classic) first, then `lang/<locale>/dialog.tlk` (EE; `--lang`,
  default en_US). `dialogf.tlk` is supported through `female=True`. Both are TLK V1.
* **IDS:** opcode names and signatures always come from the install's own TRIGGER.IDS/ACTION.IDS (EE adds ids such
  as extra triggers and actions). The IESDP-derived fallback table is only for incomplete dev installs.
  Unknown opcodes keep their raw number (`Trigger_0x4xxx`, `Action_N`) and get logged.
* **BCS objects:** 12 ints for IWD/BG2/EE (EE may append fields, which are ignored); PST layout auto-detected (14).
  IWD2 still needs checking.
* **DLG:** EE transition flags bit 9 (immediate actions) and bit 10 (clear actions) are parsed but not yet acted on.
* **Resources:** EE keeps BIFs uncompressed under `data/`, and overrides in `override/`. `iefs` resolves both
  layouts.

"""Commissioned (AI-generated, owner's own) NPC portraits -> ToEE portrait TGAs + portraits.mes entries.

Ids are 9900+ in steps of 10 (batches 2-5 run past 9999: 10000-10394, flips 10310+; batch 6 10400-10694, flips 10700-10974; batch 7 11000-11244, flip 11500-11504) (Co8 uses 9000-9754). Per id: +0 _b 130x150, +1 _m 42x37, +2 _s 53x47, +3 _s_grey, +4 _m_grey,
the vanilla NPC layout (vanilla leaves +0 empty for NPCs; we put the big portrait there like the PC entries do).
Sources: art/portraits/<key>/ie_<key>_{big,m,s}.png (see /workspace/portrait-commission specs).
The keg portrait (id 15400) is not committed: it is generated at convert/build time from the
user's IWD2 keg BAM (standing frame) or, if that is missing, the ToEE barrel texture (mesh 11013).
"""
import os, re, sys
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(os.path.dirname(HERE), 'art', 'portraits')
MASTERS = os.environ.get('IE_PORTRAIT_MASTERS', '/workspace/portrait-art/masters')   # ie_<key>/ie_<key>_master.png
# key -> (portraits.mes base id, display name used in file names)
ART_IDS = {
    'jemeliah': (12990, 'Jemeliah'),
    'ragni_bellows': (13000, 'RagniBellows'),
    'denham_fisher': (13010, 'DenhamFisher'),
    'maxiel': (13020, 'Maxiel'),
    'valin': (13030, 'Valin'),
    'garradun': (13040, 'Garradun'),
    'deagle': (13050, 'Deagle'),
    'urbek': (13060, 'Urbek'),
    'doppelganger': (13070, 'Doppelganger'),
    'harlesford': (13080, 'Harlesford'),
    'caulder': (13090, 'Caulder'),
    'weapon_instructor': (13100, 'WeaponInstructor'),
    'menon': (13110, 'Menon'),
    'rukwurm': (13120, 'Rukwurm'),
    'ulek': (13130, 'Ulek'),

    'crandall': (12930, 'Crandall'),
    'eldgull': (12940, 'Eldgull'),
    'cahl_hyred': (12950, 'CahlHyred'),
    'veira': (12960, 'Veira'),
    'ghille_laider': (12970, 'GhilleLaider'),
    'loman': (12980, 'Loman'),
    'eh_expedition_sellsword': (11400, 'EHSellsword'),
    'eh_mercenary_veteran': (12800, 'MercenaryVeteran'),   # generic sellsword (2nd sellsword variant), for later pools
    'hrothgar': (9900, 'Hrothgar'), 'everard': (9910, 'Everard'), 'arundel': (9920, 'Arundel'),
    'poquelin': (9930, 'Poquelin'), 'belhifet': (9940, 'Belhifet'), 'yxunomei': (9950, 'Yxunomei'),
    'kresselack': (9960, 'Kresselack'), 'conlan': (9970, 'Conlan'),
    # batch 2: IWD2
    'ulbrec': (9980, 'Ulbrec'), 'shawford': (9990, 'Shawford'), 'hedron': (10000, 'Hedron'), 'oswald': (10010, 'Oswald'),
    'nathaniel': (10020, 'Nathaniel'), 'isair': (10030, 'Isair'), 'madae': (10040, 'Madae'), 'ennelia': (10050, 'Ennelia'),
    # batch 3: IWD2 secondary NPCs
    'elytharra': (10060, 'Elytharra'), 'deirdre': (10070, 'Deirdre'), 'koluhm': (10080, 'Koluhm'), 'phaen': (10090, 'Phaen'),
    'reig': (10100, 'Reig'), 'guthewulf': (10110, 'Guthewulf'), 'iselore': (10120, 'Iselore'), 'kickshaw': (10130, 'Kickshaw'),
    # batch 4: children, a squirrel, townsfolk
    'damien': (10140, 'Damien'), 'eboy1': (10150, 'Boy1'), 'eboy2': (10160, 'Boy2'), 'egirl1': (10170, 'Girl1'),
    'egirl2': (10180, 'Girl2'), 'squirrel': (10190, 'Squirrel'), 'fisherwoman': (10200, 'Fisherwoman'),
    'townsman_old': (10210, 'OldTownsman'),
    'merchant_stout': (10220, 'StoutMerchant'),   # first Hedron art (replaced by the revision); generic, unmapped for now
    # batch 5: monsters; *_varB = the upgraded variant (elite/chief/high-level spawns)
    'yeti': (10230, 'Yeti'), 'yeti_varB': (10240, 'YetiB'), 'verbeeg': (10250, 'Verbeeg'),
    'frost_giant': (10260, 'FrostGiant'), 'frost_giant_varB': (10270, 'FrostGiantB'), 'winter_wolf': (10280, 'WinterWolf'),
    'boring_beetle': (10290, 'BoringBeetle'), 'boring_beetle_varB': (10300, 'BoringBeetleB'),
    # batch 6: monsters; *_elite = upgraded variant; matriarch / abominable snowman are bosses (no flip)
    'hook_horror': (10400, 'HookHorror'),
    'hook_horror_elite': (10410, 'HookHorrorB'),
    'hook_horror_matriarch': (10420, 'HookHorrorMatriarch'),
    'snow_troll': (10430, 'SnowTroll'),
    'snow_troll_elite': (10440, 'SnowTrollB'),
    'ice_troll': (10450, 'IceTroll'),
    'ice_troll_elite': (10460, 'IceTrollB'),
    'yuanti': (10470, 'Yuanti'),
    'yuanti_elite': (10480, 'YuantiB'),
    'yuanti_abomination': (10490, 'YuantiAbomination'),
    'lizardman': (10500, 'Lizardman'),
    'lizardman_elite': (10510, 'LizardmanB'),
    'dire_wolf': (10520, 'DireWolf'),
    'dire_wolf_elite': (10530, 'DireWolfB'),
    'malarite': (10540, 'Malarite'),
    'malarite_elite': (10550, 'MalariteB'),
    'umber_hulk': (10560, 'UmberHulk'),
    'bombardier_beetle': (10570, 'BombardierBeetle'),
    'rhino_beetle': (10580, 'RhinoBeetle'),
    'wight': (10590, 'Wight'),
    'wight_elite': (10600, 'WightB'),
    'salamander': (10610, 'Salamander'),
    'salamander_frost': (10620, 'FrostSalamander'),
    'skeleton_elite': (10630, 'ArmoredSkeleton'),
    'abominable_snowman': (10640, 'AbominableSnowman'),
    'winter_wolf_elite': (10650, 'WinterWolfB'),
    'orc_shaman': (10660, 'OrcShaman'),
    'orc_elite': (10670, 'OrcElite'),
    'goblin_elite': (10680, 'GoblinElite'),
    'wyvern': (10690, 'Wyvern'),
    # batch 7: IWD2 Targos named NPCs and goblin leaders (12 of 25 delivered)
    'caballus': (11000, 'Caballus'),
    'ghotrag': (11010, 'Ghotrag'),
    'vghotan': (11020, 'Vghotan'),
    'black_geoffrey': (11030, 'BlackGeoffrey'),
    'blanchard_pike': (11040, 'BlanchardPike'),
    'olap': (11050, 'Olap'),
    'jorun': (11060, 'Jorun'),
    'swift_thomas': (11070, 'SwiftThomas'),
    'illigmar': (11080, 'Illigmar'),
    'gohar': (11090, 'Gohar'),
    'magdar': (11100, 'Magdar'),
    'lumbar': (11110, 'Lumbar'),
    'nolan': (11120, 'Nolan'),
    'firtha': (11130, 'Firtha'),
    'brogan': (11140, 'Brogan'),
    'screed': (11150, 'Screed'),
    'tarran': (11160, 'Tarran'),
    'anson': (11170, 'Anson'),
    'isherwood': (11180, 'Isherwood'),
    'gable': (11190, 'Gable'),
    'kadence': (11200, 'Kadence'),
    'niles': (11210, 'Niles'),
    'honest_jon': (11220, 'HonestJon'),
    'tabard_mooncalf': (11230, 'TabardMooncalf'),
    'drill_sergeant': (11240, 'DrillSergeant'),
    # batch 8 generic monster/townsfolk art (from main) for IWD2 stand-ins
    'pool_fisher_young': (11460, 'FisherYoung'),
    'pool_fisher_old': (11470, 'FisherOld'),
    'pool_fishwife': (11480, 'Fishwife'),
    'pool_dockworker': (11490, 'Dockworker'),
    'pool_dockworker_f': (11510, 'DockhandF'),
    'pool_tempus_priest': (11520, 'TempusPriest'),
    'pool_tempus_priestess': (11530, 'TempusPriestess'),
    'mon_lizardman_varB': (12820, 'LizardmanB'),
    'mon_mummy_varB': (12840, 'MummyB'),
    'mon_shadow_varB': (12860, 'ShadowB'),
    'mon_yuanti_varB': (12880, 'YuantiB'),
    'pool_kul_elder_m': (12900, 'KulElderM'),
    'mon_beetle_cellar': (11750, 'BeetleCellar'),
    'mon_bombardier_beetle': (11760, 'BombardierBeetle'),
    'mon_cornugon': (12020, 'Cornugon'),
    'mon_frost_giant': (11900, 'FrostGiant'),
    'mon_frost_salamander': (11860, 'FrostSalamander'),
    'mon_ghoul': (11790, 'Ghoul'),
    'mon_goblin_archer_vale': (11700, 'GoblinArcherVale'),
    'mon_goblin_snow': (11690, 'GoblinSnow'),
    'mon_harpy': (11980, 'Harpy'),
    'mon_hook_horror': (11930, 'HookHorror'),
    'mon_ice_troll': (11880, 'IceTroll'),
    'mon_iron_golem': (12010, 'IronGolem'),
    'mon_lizardman': (11830, 'Lizardman'),
    'mon_minotaur': (11990, 'Minotaur'),
    'mon_mummy': (11820, 'Mummy'),
    'mon_ogre': (11960, 'Ogre'),
    'mon_orc': (11710, 'Orc'),
    'mon_orc_shadowed': (11720, 'OrcShadowed'),
    'mon_orog': (11950, 'Orog'),
    'mon_sahuagin': (12000, 'Sahuagin'),
    'mon_salamander': (11850, 'Salamander'),
    'mon_shadow': (11810, 'Shadow'),
    'mon_skeleton_vale': (11770, 'SkeletonVale'),
    'mon_spider': (11940, 'Spider'),
    'mon_troll': (11870, 'Troll'),
    'mon_umber_hulk': (11920, 'UmberHulk'),
    'mon_verbeeg': (11890, 'Verbeeg'),
    'mon_wight': (11800, 'Wight'),
    'mon_winter_wolf_snow': (11740, 'WinterWolfSnow'),
    'mon_wolf_snow': (11730, 'WolfSnow'),
    'mon_wyvern': (11970, 'Wyvern'),
    'mon_yeti': (11910, 'Yeti'),
    'mon_yuanti': (11840, 'Yuanti'),
    'mon_zombie': (11780, 'Zombie'),
    'pool_beggar': (11660, 'Beggar'),
    'pool_captive': (11670, 'Captive'),
    'pool_hunter': (11650, 'Hunter'),
    'pool_innkeeper_f': (11580, 'InnkeeperF'),
    'pool_kul_child': (11620, 'KulChild'),
    'pool_kul_elder_f': (11590, 'KulElderF'),
    'pool_kul_villager_f': (11610, 'KulVillagerF'),
    'pool_kul_villager_m': (11600, 'KulVillagerM'),
    'pool_merchant_m': (11560, 'MerchantM'),
    'pool_merchant_far': (11570, 'MerchantFar'),
    'pool_militia_m': (11540, 'MilitiaM'),
    'pool_militia_f': (11550, 'MilitiaF'),
    'pool_reghed_warrior_f': (11640, 'ReghedWarriorF'),
    'pool_reghed_warrior_m': (11630, 'ReghedWarriorM'),
    'pool_sage': (11680, 'Sage'),
    # batch 10A: IWD Chapter 1 (Kuldahar)
    'orrick': (13140, 'Orrick'),
    # batch 10B: Chapter 1 (Kuldahar Pass, Kuldahar, Vale of Shadows, Shaengarne Ford & Bridge)
    'hjollder': (13150, 'Hjollder'),
    'calliana': (13160, 'Calliana'),
    'weenog': (13170, 'Weenog'),
    'ferg': (13180, 'Ferg'),
    'aldwin': (13200, 'Aldwin'),
    'amelia': (13210, 'Amelia'),
    'whitcomb': (13220, 'Whitcomb'),
    'gerth': (13230, 'Gerth'),
    'urnst': (13240, 'Urnst'),
    'kumirek': (13250, 'Mirek'),
    'nate': (13260, 'Nate'),
    'sheemish': (13270, 'Sheemish'),
    'jermsy': (13280, 'Jermsy'),
    'ghereg': (13290, 'Ghereg'),
    'uligar': (13300, 'Uligar'),
    'lysanbar': (13310, 'LysanBarmaid'),
    'lysan': (13320, 'Lysan'),
    'therik': (13330, 'Therik'),
    'mytos': (13340, 'Mytos'),
    'spguard': (13350, 'SpectralGuard'),
    '20dereth': (13370, 'Dereth'),
    '20sabrin': (13380, 'Sabrina'),
    '20emma': (13390, 'Emma'),
    '20kaitln': (13400, 'Kaitlin'),
    '20arte': (13410, 'Arte'),
    '20kris': (13420, 'Kristian'),
    '20kntvir': (13430, 'WarriorOfVirtue'),
    '20orcchf': (13440, 'Torak'),
    '20vrek': (13450, 'Vrek'),
    '21gaernt': (13460, 'Gaernat'),
    '21orccom': (13470, 'Guthma'),
    '21xuki': (13480, 'Xuki'),
    'kubear': (13490, 'CaveBear'),
    'mcar': (13510, 'CarrionCrawler'),
    'ktsmg2': (13530, 'SkeletalMage'),
    '20grnslm': (13550, 'GreenSlime'),
    '20ocrjel': (13570, 'OchreJelly'),
    '20borarc': (13590, 'ArcticBoar'),
    '20snolep': (13610, 'SnowLeopard'),
    '21hghsnk': (13630, 'HighlandSnake'),
    '21werrat': (13650, 'Wererat'),
    '21werbgr': (13670, 'Werebadger'),
    '21bugcpt': (13690, 'Bugbear'),
    '21elfmge': (13710, 'LegionMage'),
    '21spdqn': (13730, 'PhaseSpider'),
    # batch 11: IWD2 Horde Fortress (AR3000-AR3101)
    '31sherin': (13750, 'Sherincal'),
    '31brasto': (13760, 'Braston'),
    '30yquogg': (13770, 'Yquog'),
    '30gobvun': (13780, 'Vunarg'),
    '30gobkru': (13790, 'Kruntur'),
    '30gobpon': (13800, 'Pondmuk'),
    '30ilquag': (13810, 'Ilquog'),
    '30tequag': (13820, 'Tequog'),
    '30ogrgar': (13830, 'Gark'),
    '30orotas': (13840, 'Taskmaster'),
    '30orctru': (13850, 'Trugnuk'),
    '30gobmok': (13860, 'Mokrul'),
    '30gobogr': (13870, 'Ogrok'),
    '30hobgum': (13880, 'Gumph'),
    '30orcgot': (13890, 'GothogZorgar'),
    '30oropus': (13900, 'Pusmug'),
    '30oty': (13910, 'Otyugh'),
    '30dfdnd': (13930, 'DrownedDead'),
    '00welp': (13950, 'BarghestWhelp'),
    '30wolwor': (13970, 'Worg'),
    '30beetq': (13990, 'FireBeetleQueen'),
    # Chapter 2 first 8 (IWD2 Western Pass / Ice Temple)
    'fomorian_giant': (14570, 'FomorianGiant'),
    'remorhaz': (14580, 'Remorhaz'),
    'queen_remorhaz': (14590, 'QueenRemorhaz'),
    'ice_golem': (14600, 'IceGolem'),
    'crystal_golem': (14610, 'CrystalGolem'),
    'doom_guard': (14620, 'DoomGuard'),
    'white_abishai': (14630, 'WhiteAbishai'),
    'polar_bear': (14640, 'PolarBear'),
    # Chapter 2 batch 2: named Ice Wall / Ice Temple characters (unique, no flip)
    'zack': (14240, 'Zack'),
    'aocha': (14250, 'Aocha'),
    'cathin': (14260, 'Cathin'),
    'lysara': (14270, 'Lysara'),
    'oria': (14280, 'Oria'),
    'xhaan': (14290, 'Xhaan'),
    'ondabo': (14300, 'Ondabo'),
    'nickademus': (14310, 'Nickademus'),
    'ingrath': (14320, 'Ingrath'),
    'rahm': (14330, 'Rahm'),
    'rengar': (14340, 'Rengar'),
    'master_of_locks': (14350, 'MasterOfLocks'),
    'talisman_assassin': (14360, 'TalismanAssassin'),
    'talisman_bishop': (14370, 'TalismanBishop'),
    'talisman_mystic': (14380, 'TalismanMystic'),
    'talisman_warrior': (14390, 'TalismanWarrior'),
    # Chapter 2 batch 3: beodaewn_follower is spec #53; the other 13 are extra
    # generic monsters (not the #40-56 Aurilite/soldier pools). IDs 14660-14780
    # and flips 14800-14920 sit in the free 14660-15090 block. Keg stays 15400.
    'beodaewn_follower': (14530, 'BeodaewnFollower'),
    'aerial_servant': (14660, 'AerialServant'),
    'bone_scavenger': (14670, 'BoneScavenger'),
    'creeping_doom': (14680, 'CreepingDoom'),
    'cyclops': (14690, 'Cyclops'),
    'djinni': (14700, 'Djinni'),
    'efreeti': (14710, 'Efreeti'),
    'gelugon': (14720, 'Gelugon'),
    'glabrezu': (14730, 'Glabrezu'),
    'greater_feyr': (14740, 'GreaterFeyr'),
    'panther': (14750, 'Panther'),
    'red_abishai': (14760, 'RedAbishai'),
    'shambling_mound': (14770, 'ShamblingMound'),
    'spotted_lion': (14780, 'SpottedLion'),
}

# Generic monsters also get a left/right mirrored copy (own id) for per-instance variety. Named NPCs don't.
FLIPS = {
    'eh_mercenary_veteran': 12810,
    'yeti': 10310, 'yeti_varB': 10320, 'verbeeg': 10330, 'frost_giant': 10340, 'frost_giant_varB': 10350,
    'winter_wolf': 10360, 'boring_beetle': 10370, 'boring_beetle_varB': 10380, 'squirrel': 10390,
    'hook_horror': 10700,
    'hook_horror_elite': 10710,
    'snow_troll': 10720,
    'snow_troll_elite': 10730,
    'ice_troll': 10740,
    'ice_troll_elite': 10750,
    'yuanti': 10760,
    'yuanti_elite': 10770,
    'yuanti_abomination': 10780,
    'lizardman': 10790,
    'lizardman_elite': 10800,
    'dire_wolf': 10810,
    'dire_wolf_elite': 10820,
    'malarite': 10830,
    'malarite_elite': 10840,
    'umber_hulk': 10850,
    'bombardier_beetle': 10860,
    'rhino_beetle': 10870,
    'wight': 10880,
    'wight_elite': 10890,
    'salamander': 10900,
    'salamander_frost': 10910,
    'skeleton_elite': 10920,
    'winter_wolf_elite': 10930,
    'orc_shaman': 10940,
    'orc_elite': 10950,
    'goblin_elite': 10960,
    'wyvern': 10970,
    'drill_sergeant': 11500,   # batch 7 generic role
    'pool_fisher_young': 12200,
    'pool_fisher_old': 12210,
    'pool_fishwife': 12220,
    'pool_dockworker': 12230,
    'pool_dockworker_f': 12240,
    'pool_tempus_priest': 12250,
    'pool_tempus_priestess': 12260,
    'mon_lizardman_varB': 12830,
    'mon_mummy_varB': 12850,
    'mon_shadow_varB': 12870,
    'mon_yuanti_varB': 12890,
    'pool_kul_elder_m': 12910,
    'mon_beetle_cellar': 12480,
    'mon_bombardier_beetle': 12490,
    'mon_cornugon': 12750,
    'mon_frost_giant': 12630,
    'mon_frost_salamander': 12590,
    'mon_ghoul': 12520,
    'mon_goblin_archer_vale': 12430,
    'mon_goblin_snow': 12420,
    'mon_harpy': 12710,
    'mon_hook_horror': 12660,
    'mon_ice_troll': 12610,
    'mon_iron_golem': 12740,
    'mon_lizardman': 12560,
    'mon_minotaur': 12720,
    'mon_mummy': 12550,
    'mon_ogre': 12690,
    'mon_orc': 12440,
    'mon_orc_shadowed': 12450,
    'mon_orog': 12680,
    'mon_sahuagin': 12730,
    'mon_salamander': 12580,
    'mon_shadow': 12540,
    'mon_skeleton_vale': 12500,
    'mon_spider': 12670,
    'mon_troll': 12600,
    'mon_umber_hulk': 12650,
    'mon_verbeeg': 12620,
    'mon_wight': 12530,
    'mon_winter_wolf_snow': 12470,
    'mon_wolf_snow': 12460,
    'mon_wyvern': 12700,
    'mon_yeti': 12640,
    'mon_yuanti': 12570,
    'mon_zombie': 12510,
    'pool_beggar': 12390,
    'pool_captive': 12400,
    'pool_hunter': 12380,
    'pool_innkeeper_f': 12310,
    'pool_kul_child': 12350,
    'pool_kul_elder_f': 12320,
    'pool_kul_villager_f': 12340,
    'pool_kul_villager_m': 12330,
    'pool_merchant_m': 12290,
    'pool_merchant_far': 12300,
    'pool_militia_m': 12270,
    'pool_militia_f': 12280,
    'pool_reghed_warrior_f': 12370,
    'pool_reghed_warrior_m': 12360,
    'pool_sage': 12410,
    # batch 10B: Chapter 1 flips
    'ferg': 13190,
    'spguard': 13360,
    'kubear': 13500,
    'mcar': 13520,
    'ktsmg2': 13540,
    '20grnslm': 13560,
    '20ocrjel': 13580,
    '20borarc': 13600,
    '20snolep': 13620,
    '21hghsnk': 13640,
    '21werrat': 13660,
    '21werbgr': 13680,
    '21bugcpt': 13700,
    '21elfmge': 13720,
    '21spdqn': 13740,
    # batch 11: Horde Fortress monster flips
    '30oty': 13920,
    '30dfdnd': 13940,
    '00welp': 13960,
    '30wolwor': 13980,
    '30beetq': 14000,
    # Chapter 2 first 8 (queen remorhaz is a unique boss, no flip)
    'fomorian_giant': 15310,
    'remorhaz': 15320,
    'ice_golem': 15330,
    'crystal_golem': 15340,
    'doom_guard': 15350,
    'white_abishai': 15360,
    'polar_bear': 15370,
    # Chapter 2 batch 3 generics
    'beodaewn_follower': 15270,
    'aerial_servant': 14800,
    'bone_scavenger': 14810,
    'creeping_doom': 14820,
    'cyclops': 14830,
    'djinni': 14840,
    'efreeti': 14850,
    'gelugon': 14860,
    'glabrezu': 14870,
    'greater_feyr': 14880,
    'panther': 14890,
    'red_abishai': 14900,
    'shambling_mound': 14910,
    'spotted_lion': 14920,
}

# Face boxes on the 1200x1384 master, set by eye: (centre x, top of head/hair/crown, bottom of chin/beard).
# _m/_s are recropped from these (whole head + margin under the chin, like vanilla NPC_6001_m_Terjon);
# the commissioned _m/_s PNGs are cropped too tight. A key without a box keeps its source _m/_s.
FACE = {
    'hrothgar': (590, 120, 800), 'everard': (630, 120, 820), 'arundel': (530, 90, 770), 'poquelin': (620, 80, 790),
    'belhifet': (420, 170, 860), 'yxunomei': (580, 110, 840), 'kresselack': (620, 50, 880), 'conlan': (650, 170, 850),
    'ulbrec': (520, 150, 730), 'shawford': (560, 180, 830), 'hedron': (580, 95, 800), 'oswald': (620, 120, 800),
    'nathaniel': (500, 200, 880), 'isair': (560, 150, 850), 'madae': (600, 120, 870), 'ennelia': (600, 220, 880),
    'elytharra': (590, 90, 700), 'deirdre': (560, 90, 700), 'koluhm': (650, 150, 870), 'phaen': (600, 100, 810),
    'reig': (565, 120, 820), 'guthewulf': (600, 115, 1000), 'iselore': (625, 120, 900), 'kickshaw': (550, 160, 830),
    'damien': (585, 140, 870), 'eboy1': (605, 170, 940), 'eboy2': (625, 140, 870), 'egirl1': (645, 115, 700),
    'egirl2': (635, 115, 880), 'squirrel': (625, 165, 960), 'fisherwoman': (675, 95, 730), 'townsman_old': (620, 165, 940),
    'merchant_stout': (580, 130, 810),
    'yeti': (600, 165, 960), 'yeti_varB': (645, 130, 1000), 'verbeeg': (610, 115, 915), 'frost_giant': (600, 200, 1050),
    'frost_giant_varB': (620, 150, 1000), 'winter_wolf': (605, 210, 1010), 'boring_beetle': (610, 250, 1050),
    'boring_beetle_varB': (500, 250, 1050),
    'hook_horror': (500, 150, 850),
    'hook_horror_elite': (520, 180, 900),
    'hook_horror_matriarch': (580, 150, 900),
    'snow_troll': (580, 170, 850),
    'snow_troll_elite': (540, 200, 880),
    'ice_troll': (780, 250, 950),
    'ice_troll_elite': (700, 200, 880),
    'yuanti': (560, 180, 750),
    'yuanti_elite': (600, 80, 820),
    'yuanti_abomination': (600, 170, 780),
    'lizardman': (690, 250, 850),
    'lizardman_elite': (620, 150, 900),
    'dire_wolf': (600, 180, 1020),
    'dire_wolf_elite': (720, 180, 1000),
    'malarite': (600, 120, 860),
    'malarite_elite': (560, 80, 900),
    'umber_hulk': (600, 180, 1000),
    'bombardier_beetle': (600, 180, 1100),
    'rhino_beetle': (600, 150, 1100),
    'wight': (600, 130, 860),
    'wight_elite': (600, 70, 850),
    'salamander': (600, 100, 800),
    'salamander_frost': (720, 120, 800),
    'skeleton_elite': (600, 70, 880),
    'abominable_snowman': (620, 100, 1000),
    'winter_wolf_elite': (640, 120, 950),
    'orc_shaman': (570, 130, 830),
    'orc_elite': (610, 130, 830),
    'goblin_elite': (600, 130, 880),
    'wyvern': (520, 250, 750),
    'caballus': (530, 210, 770),
    'ghotrag': (600, 250, 880),
    'vghotan': (560, 150, 800),
    'black_geoffrey': (560, 125, 740),
    'blanchard_pike': (670, 175, 840),
    'olap': (560, 140, 720),
    'jorun': (530, 125, 770),
    'swift_thomas': (590, 110, 800),
    'illigmar': (490, 155, 800),
    'gohar': (560, 210, 800),
    'magdar': (530, 140, 700),
    'lumbar': (490, 105, 740),
    'nolan': (615, 90, 650),
    'firtha': (585, 150, 660),
    'brogan': (585, 90, 710),
    'screed': (560, 90, 660),
    'tarran': (615, 90, 650),
    'anson': (640, 120, 650),
    'isherwood': (640, 120, 650),
    'gable': (610, 120, 620),
    'kadence': (615, 150, 680),
    'niles': (615, 90, 650),
    'honest_jon': (590, 180, 700),
    'tabard_mooncalf': (560, 120, 650),
    'drill_sergeant': (615, 150, 720),
    # Chapter 2: boxes set by eye on the 1200x1384 master so _m/_s keep the whole
    # head (horns, hair, crown, ears, skull-top) in frame, face centred.
    'fomorian_giant': (640, 110, 600),
    'remorhaz': (580, 0, 500),
    'queen_remorhaz': (560, 0, 520),
    'ice_golem': (600, 80, 560),
    'crystal_golem': (620, 90, 540),
    'doom_guard': (600, 70, 540),
    'white_abishai': (680, 50, 530),
    'polar_bear': (560, 40, 620),
    'zack': (650, 50, 530),
    'aocha': (620, 150, 640),
    'cathin': (600, 90, 530),
    'lysara': (600, 70, 510),
    'oria': (640, 70, 530),
    'xhaan': (610, 80, 550),
    'ondabo': (630, 50, 520),
    'nickademus': (600, 90, 640),
    'ingrath': (650, 110, 600),
    'rahm': (600, 80, 580),
    'rengar': (600, 60, 500),
    'master_of_locks': (700, 90, 630),
    'talisman_assassin': (680, 90, 620),
    'talisman_bishop': (640, 80, 560),
    'talisman_mystic': (650, 70, 550),
    'talisman_warrior': (640, 180, 630),
    'aerial_servant': (580, 16, 500),
    'beodaewn_follower': (610, 90, 560),
    'bone_scavenger': (680, 40, 550),
    'creeping_doom': (580, 220, 780),
    'cyclops': (700, 70, 600),
    'djinni': (580, 40, 640),
    'efreeti': (580, 110, 550),
    'gelugon': (560, 16, 560),
    'glabrezu': (540, 110, 600),
    'greater_feyr': (590, 90, 600),
    'panther': (560, 0, 580),
    'red_abishai': (540, 90, 570),
    'shambling_mound': (570, 140, 680),
    'spotted_lion': (600, 50, 680),
}
TOP_PAD, CHIN_PAD = 0.06, 0.14   # fraction of head height above the top / below the chin
SIZES = {'b': (130, 150), 'm': (42, 37), 's': (53, 47)}
# Family portrait for IWD2 kegs (including Killer Mimic, Super Keg, Keg of Blasting, Smug-Looking Barrel).
# Generated at build time; not in ART_IDS so no committed IE/ToEE art lives in the repo.
# 14010-14650 (and flips 15100-15370) are reserved for the Chapter 2 commission;
# 14000 is already the fire-beetle-queen flip. The keg is convert-time art, not in that set.
KEG_ID, KEG_NAME = 15400, 'Keg'
KEG_BAMS = ('keg02', 'keg01', 'keg03')   # standing cycle-0 frame; same prop, slightly different rips


def face_crop(master, box, size, sharpen=True):
    """Crop master to size's aspect around box = (cx, top, chin), whole head in frame, then downscale.

    If the desired crop is larger than the master, shrink it (keep aspect) before clamping
    so the face stays as centred as the canvas allows. Tiny sizes get a light unsharp mask.
    """
    cx, top, chin = box
    h = max(8, chin - top)
    y0 = top - TOP_PAD * h
    ch = h * (1 + TOP_PAD + CHIN_PAD)
    cw = ch * size[0] / size[1]
    if cw > master.width:
        s = master.width / float(cw)
        cw, ch = cw * s, ch * s
    if ch > master.height:
        s = master.height / float(ch)
        cw, ch = cw * s, ch * s
    x0 = min(max(cx - cw / 2, 0), master.width - cw)
    y0 = min(max(y0, 0), master.height - ch)
    im = master.crop((int(round(x0)), int(round(y0)), int(round(x0 + cw)), int(round(y0 + ch))))
    im = im.resize(size, Image.LANCZOS)
    if sharpen:
        pct = 90 if min(size) <= 42 else 80
        im = im.filter(ImageFilter.UnsharpMask(radius=1.0, percent=pct, threshold=2))
    return im


def recrop(key, sizes=('m', 's')):
    """Rewrite art/portraits/<key>/ie_<key>_{b,m,s}.png from the master (masters live outside the repo).

    _m/_s use FACE[key]. _b is a Lanczos downscale of the full master (already head-and-shoulders)
    plus a lighter unsharp mask. Pass sizes=('b','m','s') to also refresh the big portrait.
    """
    src = os.path.join(MASTERS, 'ie_%s' % key, 'ie_%s_master.png' % key)
    m = Image.open(src).convert('RGB')
    for k in sizes:
        dest = os.path.join(ART, key, 'ie_%s_%s.png' % (key, k))
        if k == 'b':
            im = m.resize(SIZES['b'], Image.LANCZOS)
            im = im.filter(ImageFilter.UnsharpMask(radius=1.0, percent=40, threshold=2))
            im.save(dest)
        else:
            face_crop(m, FACE[key], SIZES[k]).save(dest)


def grey(im):
    g = im.convert('L').point(lambda v: int(0.65 * v + 33))   # matches vanilla *_grey.tga levels
    out = Image.merge('RGBA', (g, g, g, im.getchannel('A')))
    return out


def files_for(key):
    base, name = ART_IDS[key]
    return {base: 'NPC_%d_b_%s.tga' % (base, name), base + 1: 'NPC_%d_m_%s.tga' % (base + 1, name),
            base + 2: 'NPC_%d_s_%s.tga' % (base + 2, name), base + 3: 'NPC_%d_s_%s_grey.tga' % (base + 3, name),
            base + 4: 'NPC_%d_m_%s_grey.tga' % (base + 4, name)}


def build(out_dir, vanilla_mes=None, ie=None, toee=None):
    """Write the TGAs and a portraits.mes (vanilla entries + ours) into out_dir (= data/art/interface/portraits).

    ie / toee (install paths or already-opened helpers) are optional: when present, derived portraits
    such as the keg (KEG_ID) are generated from the user's own game files.
    """
    os.makedirs(out_dir, exist_ok=True)
    mes = dict(vanilla_mes or {})
    for key, (base, name) in ART_IDS.items():
        src = os.path.join(ART, key, 'ie_%s_%s.png')
        if not os.path.isfile(src % (key, 'big')):
            continue
        ims = {k: Image.open(src % (key, 'big' if k == 'b' else k)).convert('RGBA') for k in SIZES}
        for k, sz in SIZES.items():
            if ims[k].size != sz:
                ims[k] = ims[k].resize(sz, Image.LANCZOS)
        fn = files_for(key)
        imgs = {base: ims['b'], base + 1: ims['m'], base + 2: ims['s'], base + 3: grey(ims['s']), base + 4: grey(ims['m'])}
        for i, f in fn.items():
            if i in mes and mes[i] and mes[i] != f:
                raise SystemExit('portrait id clash %d: %s vs %s' % (i, mes[i], f))
            imgs[i].save(os.path.join(out_dir, f))
            mes[i] = f
        if key in FLIPS:   # mirrored copy, same +0..+4 layout
            fb = FLIPS[key]
            for j, f in enumerate(files_for(key).values()):
                f = f.replace('NPC_%d_' % (base + j), 'NPC_%d_' % (fb + j)).replace('.tga', '_flip.tga')
                if fb + j in mes and mes[fb + j] and mes[fb + j] != f:
                    raise SystemExit('portrait id clash %d: %s vs %s' % (fb + j, mes[fb + j], f))
                imgs[base + j].transpose(Image.FLIP_LEFT_RIGHT).save(os.path.join(out_dir, f))
                mes[fb + j] = f
    build_derived_portraits(out_dir, mes, ie=ie, toee=toee)
    with open(os.path.join(out_dir, 'portraits.mes'), 'w', encoding='latin-1') as f:
        f.write(''.join('{%d} {%s}\n' % kv for kv in sorted(mes.items())))
    return mes



def _chroma_green(im):
    """Treat IE chroma-key green (and near-green fringes) as transparent."""
    im = im.convert('RGBA')
    px = list(im.getdata())
    out = []
    for r, g, b, a in px:
        if g >= 200 and r <= 40 and b <= 40:
            out.append((r, g, b, 0))
        elif g >= 180 and r <= 60 and b <= 60 and g > r + 80 and g > b + 80:
            out.append((r, g, b, 0))
        else:
            out.append((r, g, b, a))
    im.putdata(out)
    return im


def _fit_sprite(sprite, size, background=None):
    """Center a sprite on a ToEE portrait canvas (SIZES), keeping aspect; prefer integer nearest-neighbour scale."""
    canvas = Image.new('RGBA', size, (18, 12, 8, 255))
    if background is not None:
        bg = background.convert('RGBA')
        scale = max(size[0] / float(bg.width), size[1] / float(bg.height))
        bw, bh = max(size[0], int(round(bg.width * scale))), max(size[1], int(round(bg.height * scale)))
        bg = bg.resize((bw, bh), Image.LANCZOS)
        # darken the backdrop so the sprite reads as the subject
        bg = bg.point(lambda v: int(v * 0.45))
        x, y = (bw - size[0]) // 2, (bh - size[1]) // 2
        canvas.paste(bg.crop((x, y, x + size[0], y + size[1])), (0, 0))
    sw, sh = sprite.size
    if sw < 1 or sh < 1:
        return canvas
    target_h = int(size[1] * 0.90)
    target_w = int(size[0] * 0.86)
    scale = min(target_w / float(sw), target_h / float(sh))
    iscale = max(1, int(round(scale)))
    if abs(iscale - scale) <= 0.2:
        nw, nh, filt = sw * iscale, sh * iscale, Image.NEAREST
    else:
        nw, nh, filt = max(1, int(round(sw * scale))), max(1, int(round(sh * scale))), Image.LANCZOS
    spr = sprite.resize((nw, nh), filt)
    x = (size[0] - nw) // 2
    y = size[1] - nh - max(3, size[1] // 16)
    canvas.paste(spr, (x, y), spr)
    return canvas


def _keg_sprite_from_ie(ie):
    """Standing keg (cycle 0, frame 0) from the user's IWD2 keg01/02/03 BAMs, or None."""
    if ie is None:
        return None
    try:
        import iefs, iegui
        game = ie if hasattr(ie, 'read') else iefs.IEGame(ie)
        for ref in KEG_BAMS:
            if not game.find(ref, 'bam'):
                continue
            bam = iegui.Bam(game.read(ref, 'bam'))
            fr = bam.frame(0, 0)
            if fr is None and bam.frames:
                fr = bam.frames[0]
            if fr is None:
                continue
            im = _chroma_green(Image.fromarray(fr, 'RGBA'))
            if im.split()[-1].getbbox():
                return im
    except Exception:
        return None
    return None


def _barrel_texture_from_toee(toee):
    """The ToEE barrel mesh 11013 albedo (art/meshes/scenery/containers/barrel.tga), or None."""
    if toee is None:
        return None
    try:
        import toeedata, struct, io
        td = toee if hasattr(toee, 'read') else toeedata.ToEEData(toee)
        raw = td.read('art/meshes/scenery/containers/barrel.tga')
        # prefer PIL; fall back to a minimal 32-bit TGA reader
        try:
            im = Image.open(io.BytesIO(raw)).convert('RGBA')
            if im.size[0] >= 16:
                return im
        except Exception:
            pass
        w, h = struct.unpack_from('<HH', raw, 12)
        bpp, desc = raw[16], raw[17]
        if bpp != 32:
            return None
        pixels = raw[18:18 + w * h * 4]
        im = Image.frombytes('RGBA', (w, h), pixels)
        b, g, r, a = im.split()
        im = Image.merge('RGBA', (r, g, b, a))
        if desc & 0x20 == 0:
            im = im.transpose(Image.FLIP_TOP_BOTTOM)
        return im
    except Exception:
        return None


def keg_portrait_images(ie=None, toee=None):
    """{size-key ->  RGBA image at SIZES[k]} for the keg family portrait, or None if no source is available."""
    sprite = _keg_sprite_from_ie(ie)
    texture = _barrel_texture_from_toee(toee)
    src, bg = (sprite, texture) if sprite is not None else (texture, None)
    if src is None:
        return None
    return {k: _fit_sprite(src, sz, background=bg) for k, sz in SIZES.items()}


def _write_portrait_set(out_dir, mes, base, name, ims):
    fn = {base: 'NPC_%d_b_%s.tga' % (base, name), base + 1: 'NPC_%d_m_%s.tga' % (base + 1, name),
          base + 2: 'NPC_%d_s_%s.tga' % (base + 2, name), base + 3: 'NPC_%d_s_%s_grey.tga' % (base + 3, name),
          base + 4: 'NPC_%d_m_%s_grey.tga' % (base + 4, name)}
    imgs = {base: ims['b'], base + 1: ims['m'], base + 2: ims['s'], base + 3: grey(ims['s']), base + 4: grey(ims['m'])}
    for i, f in fn.items():
        if i in mes and mes[i] and mes[i] != f:
            raise SystemExit('portrait id clash %d: %s vs %s' % (i, mes[i], f))
        imgs[i].save(os.path.join(out_dir, f))
        mes[i] = f
    return mes


def build_derived_portraits(out_dir, mes, ie=None, toee=None):
    """Generate portraits that are derived from the user's game files (never committed)."""
    ims = keg_portrait_images(ie=ie, toee=toee)
    if ims:
        _write_portrait_set(out_dir, mes, KEG_ID, KEG_NAME, ims)
    return mes


def vanilla(toee):
    import toeedata
    return toeedata.ToEEData(toee).mes('art/interface/portraits/portraits.mes')


if __name__ == '__main__':   # ie_portraits.py <out>/data/art/interface/portraits [toee root] | ie_portraits.py recrop [key...]
    if sys.argv[1] == 'recrop':
        for k in sys.argv[2:] or sorted(FACE):
            recrop(k)
        sys.exit()
    build(sys.argv[1], vanilla(sys.argv[2]) if len(sys.argv) > 2 else None,
          toee=sys.argv[2] if len(sys.argv) > 2 else None,
          ie=sys.argv[3] if len(sys.argv) > 3 else None)

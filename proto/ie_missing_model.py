"""Visible fallback art for creatures lacking an animation mapping. Built from local ToEE data."""
from io import BytesIO
from pathlib import Path
import struct

PROTO = 14976
MODEL = 19876
# Keep newly restored spawn scripts outside all published campaign ranges.
SPAWN_SCRIPT_OFFSET = 12000
STEM = 'monsters/ie2toee/pink_chicken'
STOCK = 'art/meshes/monsters/chickens/chicken-white/chicken-white'


def register(protos):
    # Use a medium, combat-capable creature with the source CRE's converted stats.
    # The livestock prototype has Tiny size, animal AI, and wandering behavior.
    if PROTO in protos and protos[PROTO][34] != str(MODEL):
        raise ValueError('Pink chicken prototype %d already in use' % PROTO)
    row = [''] * len(protos[14000])
    row[0], row[1], row[23] = str(PROTO), 'obj_t_npc', str(PROTO)
    row[24], row[27], row[34] = 'size_medium', 'mat_flesh', str(MODEL)
    row[101:107] = ['10'] * 6
    row[113], row[163] = 'align_true_neutral', 'mc_type_humanoid'
    protos[PROTO] = row
    return row


def recover(index, animation, family):
    name = animation.lower().replace('_', ' ').strip()
    if (name.startswith(('invisible', 'static ')) or name in ('deer', 'cow', 'horse')
            or family in ('livestock', 'bird')):
        return None
    # Some IE animation names have a recognizable stock ToEE counterpart.
    equivalents = {'bugbear': 1079, 'drowned dead': 1032, 'worg': 1006}
    equivalent = equivalents.get(name)
    if equivalent and index.by_model.get(equivalent):
        return index.by_model[equivalent][0], equivalent, 'animation match'
    if MODEL in index.meshes and index.meshes[MODEL].replace('\\', '/').lower() != STEM:
        raise ValueError('Pink chicken mesh number %d already in use' % MODEL)
    register(index.protos)
    return PROTO, MODEL, 'pink chicken'


def write_art(td, out):
    """Give the clone its own SKM material slot, texture, and animation path."""
    from PIL import Image, ImageOps
    root = Path(out)
    models = root/'data/art/meshes'
    base = models/STEM
    base.parent.mkdir(parents=True, exist_ok=True)
    mesh = bytearray(td.read(STOCK + '.skm'))
    count, offset = struct.unpack_from('<II', mesh, 8)
    if count != 1 or offset + 128 > len(mesh):
        raise ValueError('Unexpected white chicken SKM material table')
    path = 'art/meshes/' + STEM
    mesh[offset:offset + 128] = (path + '.mdf').encode('ascii').ljust(128, b'\0')
    base.with_suffix('.skm').write_bytes(mesh)
    base.with_suffix('.ska').write_bytes(td.read(STOCK + '.ska'))
    base.with_suffix('.mdf').write_text('General\nTexture 0 "%s.tga"\nDouble\nNotLit\n' % path)
    original = Image.open(BytesIO(td.read(STOCK + '32.tga'))).convert('RGBA')
    pink = ImageOps.colorize(original.convert('L'), (147, 0, 90), (255, 51, 213))
    pink.putalpha(original.getchannel('A'))
    pink.save(base.with_suffix('.tga'))
    ext = models/'ext'
    ext.mkdir(exist_ok=True)
    (ext/'ie2toee_missing_model.mes').write_text('{%d}{%s}\n' % (MODEL, STEM.replace('/', '\\')))


def write_assets(index, out):
    write_art(index.td, out)
    rules = Path(out)/'modules/ToEE/rules/protos'
    rules.mkdir(parents=True, exist_ok=True)
    (rules/'ie2toee_missing_model.tab').write_text('\t'.join(register(index.protos)).rstrip('\r\n') + '\n', encoding='latin1')

"""Install the Targos Guard reputation from the player's own reputation tables."""
from ie_reputation import install_reputation


def install(td, install_root):
    install_reputation(td, install_root, 'ToEE', 'ie_targos_reputation',
                       'Ally of the Targos Guard',
                       'You came to Targos to help defend the town against the goblin horde.',
                       'The palisade defenders recognize your party as allies in battle.')

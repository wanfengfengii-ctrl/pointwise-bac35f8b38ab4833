"""Bell-pair trial service package (alias to the sound amplifier service)."""
from sound.http import (
    SoundRequestHandler,
    create_bell_pair_server,
    create_ring_server,
    create_sound_server,
    main,
)

__all__ = [
    'SoundRequestHandler',
    'create_sound_server',
    'create_ring_server',
    'create_bell_pair_server',
    'main',
]

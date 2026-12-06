"""Top-level alias module for the bell-pair / sound service factory."""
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

if __name__ == '__main__':
    main()

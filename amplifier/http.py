"""Alias module: the amplifier service implementation lives in ``sound.http``."""
from sound.http import (
    SoundRequestHandler,
    create_bell_pair_server,
    create_ring_server,
    create_sound_server,
    main,
)

if __name__ == '__main__':
    main()

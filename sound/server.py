"""Alternative module path for the sound service entry point."""
from sound.http import (
    SoundRequestHandler,
    create_sound_server,
    main,
)

if __name__ == '__main__':
    main()

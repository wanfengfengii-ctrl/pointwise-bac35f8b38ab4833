"""Shared two-hall sound amplifier trial service.

The package init stays lazy so that ``python3 -B -m sound.http`` runs the
HTTP module as ``__main__`` without the runpy "already in sys.modules"
warning (the project's other services are likewise run as ``-m <pkg>.http``).
"""

__all__ = [
    'SoundRequestHandler',
    'create_sound_server',
    'create_ring_server',
    'create_bell_pair_server',
    'main',
]

_EXPORTS = {
    'SoundRequestHandler': 'SoundRequestHandler',
    'create_sound_server': 'create_sound_server',
    'create_ring_server': 'create_ring_server',
    'create_bell_pair_server': 'create_bell_pair_server',
    'main': 'main',
}


def __getattr__(name):
    if name in _EXPORTS:
        from sound import http as _http
        return getattr(_http, _EXPORTS[name])
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')

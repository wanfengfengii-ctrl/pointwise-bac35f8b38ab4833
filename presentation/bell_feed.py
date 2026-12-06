from dataclasses import asdict

from clock.terminal import get_bell_at_position, read_terminal_events
from service import Problem


def require_bell(clocks, meet_id, position):
    bell = get_bell_at_position(clocks, position)
    if bell is None or bell.meet_id != meet_id:
        raise Problem(400, 'invalid_bell_position')
    return bell


def read_bell(clocks, consumers, meet_id, after=None, consumer_id=None):
    if consumer_id is not None:
        if after is not None:
            raise Problem(400, 'ambiguous_bell_position')
        after = consumers.get_cursor(consumer_id, meet_id)
    if after is None:
        after = 0
    if after != 0:
        after = require_bell(clocks, meet_id, after).position
    events = read_terminal_events(clocks, meet_id, after)
    return {'meet_id': meet_id, 'after': after, 'events': [asdict(event) for event in events]}


def ack_bell(clocks, consumers, meet_id, consumer_id, position):
    bell = require_bell(clocks, meet_id, position)
    acknowledged = consumers.advance_cursor(consumer_id, meet_id, bell.position)
    return {'meet_id': meet_id, 'consumer_id': consumer_id, 'position': acknowledged}

from clock.elapsed import remaining_seconds
from presentation.captions import render_caption
from service import Problem


def read_display(floor, clocks, meet_id, turn_id):
    meet = floor.require_meet(meet_id)
    turn = meet.plan.find_turn(turn_id)
    if turn is None:
        raise Problem(404, 'unknown_turn')
    clock = clocks.get_turn(meet_id, turn_id)
    if clock is None:
        phase, remaining, spoken, granted, at = 'not_started', turn.seconds, 0, 0, None
    else:
        phase = clock.phase
        remaining = remaining_seconds(clock)
        spoken, granted, at = clock.spoken_seconds, clock.granted_seconds, clock.observed_at
    return {
        'meet_id': meet_id,
        'turn_id': turn_id,
        'speaker': turn.speaker,
        'phase': phase,
        'original_seconds': turn.seconds,
        'remaining_seconds': remaining,
        'spoken_seconds': spoken,
        'granted_seconds': granted,
        'at': at,
        'caption': render_caption(turn.speaker, phase, remaining),
    }

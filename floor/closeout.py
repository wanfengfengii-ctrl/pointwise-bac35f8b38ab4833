from clock.terminal import get_turn_terminal
from service import Problem


def build_closeout_summary(meet, clocks):
    turns = []
    for planned in meet.plan.turns:
        terminal = get_turn_terminal(clocks, meet.meet_id, planned.turn_id)
        if terminal is None:
            raise Problem(409, 'meet_incomplete', f'No formal finish for {planned.turn_id}')
        turns.append({
            'turn_id': planned.turn_id,
            'speaker': planned.speaker,
            'original_seconds': planned.seconds,
            'spoken_seconds': terminal.spoken_seconds,
            'granted_seconds': terminal.granted_seconds,
            'finished_at': terminal.finished_at,
            'bell_position': terminal.position,
        })
    return {'meet_id': meet.meet_id, 'version': meet.version, 'turns': turns}


def close_meet(floor, clocks, meet_id):
    meet = floor.require_meet(meet_id)
    if meet.summary is not None:
        return meet.summary
    summary = build_closeout_summary(meet, clocks)
    floor.save_closeout(meet_id, summary)
    return summary

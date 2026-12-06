from clock.lifecycle import initialize_turn_clock
from clock.terminal import get_turn_terminal
from service import Problem


def start_turn(floor, clocks, meet_id, turn_id, at):
    meet = floor.require_meet(meet_id)
    if meet.summary is not None:
        raise Problem(409, 'meet_closed')
    following = meet.plan.next_after(meet.current_turn)
    if following is None or following.turn_id != turn_id:
        raise Problem(409, 'turn_out_of_order')
    if meet.current_turn is not None:
        previous = get_turn_terminal(clocks, meet_id, meet.current_turn)
        if previous is None:
            raise Problem(409, 'prior_turn_not_finished')
        if at < previous.finished_at:
            raise Problem(409, 'clock_position_older', 'Start precedes the prior formal finish')
    floor.record_turn_opened(meet, turn_id, at)
    return initialize_turn_clock(clocks, meet_id, following, at)

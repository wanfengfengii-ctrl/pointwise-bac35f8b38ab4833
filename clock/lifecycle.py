from clock.elapsed import advance_elapsed
from clock.repository import TurnClock
from clock.terminal import settle_exhaustion
from service import Problem


def initialize_turn_clock(repository, meet_id, turn, at):
    clock = TurnClock(meet_id, turn.turn_id, turn.seconds, at)
    repository.create_turn(clock)
    return clock


def advance_clock(floor, repository, meet_id, turn_id, at):
    meet = floor.require_meet(meet_id)
    if meet.plan.find_turn(turn_id) is None:
        raise Problem(404, 'unknown_turn')
    if meet.current_turn != turn_id:
        raise Problem(409, 'turn_not_current')
    clock = repository.get_turn(meet_id, turn_id)
    advanced = settle_exhaustion(repository, advance_elapsed(clock, at))
    if advanced != clock:
        repository.save_turn(advanced)
    return advanced

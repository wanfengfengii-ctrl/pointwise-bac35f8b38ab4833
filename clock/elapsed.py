from dataclasses import replace

from service import Problem


class ClockPositionError(Problem):
    def __init__(self, at, previous):
        super().__init__(409, 'clock_position_older', f'Position {at} precedes the last observation {previous}')


def remaining_seconds(clock):
    return max(0, clock.original_seconds + clock.granted_seconds - clock.spoken_seconds)


def advance_elapsed(clock, at):
    if at < clock.observed_at:
        raise ClockPositionError(at, clock.observed_at)
    if clock.phase == 'finished' or at == clock.observed_at:
        return clock
    spoken = clock.spoken_seconds
    if clock.phase == 'speaking':
        spoken += min(at - clock.observed_at, remaining_seconds(clock))
    return replace(clock, observed_at=at, spoken_seconds=spoken)

from dataclasses import replace

from clock.elapsed import remaining_seconds


def settle_exhaustion(repository, clock):
    if clock.phase == 'finished' or remaining_seconds(clock) > 0:
        return clock
    if clock.appeal_id is not None:
        ruling = repository.get_applied_ruling(clock.meet_id, clock.turn_id, clock.appeal_id)
        if ruling is None:
            return replace(clock, phase='paused')
    finished = replace(clock, phase='finished')
    repository.insert_terminal(finished)
    return finished


def get_turn_terminal(repository, meet_id, turn_id):
    return repository.get_terminal(meet_id, turn_id)


def get_bell_at_position(repository, position):
    return repository.get_terminal_at_position(position)


def read_terminal_events(repository, meet_id, after):
    return repository.list_terminals_after(meet_id, after)

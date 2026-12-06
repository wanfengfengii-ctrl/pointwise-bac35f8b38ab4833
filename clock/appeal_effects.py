from dataclasses import replace

from clock.elapsed import advance_elapsed
from clock.repository import RulingReceipt
from clock.terminal import settle_exhaustion
from service import Problem


def register_admitted_appeal(repository, meet_id, turn_id, appeal_id):
    clock = repository.get_turn(meet_id, turn_id)
    if clock is None:
        raise Problem(409, 'turn_not_open')
    if clock.appeal_id != appeal_id:
        if clock.phase == 'finished':
            raise Problem(409, 'turn_finished')
        if clock.appeal_id is not None:
            raise Problem(409, 'turn_appeal_exists')
        repository.save_turn(replace(clock, appeal_id=appeal_id))
    return {'meet_id': meet_id, 'turn_id': turn_id, 'appeal_id': appeal_id, 'registered': True}


def apply_ruling(repository, meet_id, turn_id, appeal_id, kind, seconds, at):
    previous = repository.get_applied_ruling(meet_id, turn_id, appeal_id)
    if previous is not None:
        if (previous.kind, previous.seconds) != (kind, seconds):
            raise Problem(409, 'ruling_conflict')
        return previous
    clock = repository.get_turn(meet_id, turn_id)
    if clock is None or clock.appeal_id != appeal_id:
        raise Problem(409, 'appeal_not_registered')
    if clock.phase == 'finished':
        raise Problem(409, 'turn_finished')

    observed = advance_elapsed(clock, at)
    receipt = RulingReceipt(meet_id, turn_id, appeal_id, kind, seconds, at)
    repository.record_applied_ruling(receipt)
    adjusted = replace(observed, granted_seconds=seconds, phase='speaking')
    repository.save_turn(settle_exhaustion(repository, adjusted))
    return receipt

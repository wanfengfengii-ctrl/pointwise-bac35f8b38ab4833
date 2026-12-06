from service import Problem, nonempty_text


def file_appeal(repository, meet_id, turn_id, appeal_id, reason):
    for field, value in (('meet_id', meet_id), ('turn_id', turn_id), ('appeal_id', appeal_id), ('reason', reason)):
        nonempty_text(value, field)
    prior = repository.get_appeal(appeal_id)
    if prior is not None:
        if (prior.meet_id, prior.turn_id, prior.reason) != (meet_id, turn_id, reason):
            raise Problem(409, 'appeal_identity_conflict')
        return prior
    if repository.get_admitted_for_turn(meet_id, turn_id) or repository.get_pending_for_turn(meet_id, turn_id):
        raise Problem(409, 'turn_appeal_exists')
    return repository.insert_admission(meet_id, turn_id, appeal_id, reason)

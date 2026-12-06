from service import Problem


UNSPECIFIED = object()


def validate_ruling(kind, seconds=UNSPECIFIED):
    if kind == 'deny' and seconds is UNSPECIFIED:
        return 0
    if kind == 'grant' and type(seconds) is int and seconds > 0:
        return seconds
    raise Problem(400, 'invalid_ruling', 'Use deny without seconds or grant with positive integer seconds')


def decide_appeal(repository, meet_id, turn_id, appeal_id, kind, seconds=UNSPECIFIED):
    count = validate_ruling(kind, seconds)
    record = repository.require_appeal(meet_id, turn_id, appeal_id)
    if record.status != 'admitted':
        raise Problem(409, 'appeal_not_admitted')
    if record.ruling_kind is not None:
        if (record.ruling_kind, record.ruling_seconds) != (kind, count):
            raise Problem(409, 'ruling_conflict')
        return record
    return repository.store_ruling(appeal_id, kind, count)

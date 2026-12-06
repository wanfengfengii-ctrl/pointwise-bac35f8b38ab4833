from service import Problem


def open_meet(formats, floor, meet_id, version):
    if floor.get_meet(meet_id) is not None:
        raise Problem(409, 'meet_exists')
    plan = formats.get_version(version)
    if plan is None:
        raise Problem(404, 'unknown_format')
    return floor.create_meet(meet_id, version, plan)

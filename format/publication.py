from format.rules import validate_turn_specs


def publish_format(repository, turns):
    plan = validate_turn_specs(turns)
    version = repository.store_version(plan)
    return {'version': version, 'turns': plan.to_payload()}

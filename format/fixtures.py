from format.rules import validate_turn_specs


def initialize_standard_format(repository):
    plan = validate_turn_specs([
        {'turn_id': 'R1', 'speaker': '正方开篇', 'seconds': 8},
        {'turn_id': 'R2', 'speaker': '反方回应', 'seconds': 6},
    ])
    return repository.initialize_standard_version(plan)

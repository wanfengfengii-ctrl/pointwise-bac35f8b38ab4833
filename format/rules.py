from format.turn_plan import TurnPlan, TurnSpec
from service import Problem


class FormatInputError(Problem):
    def __init__(self, message):
        super().__init__(400, 'invalid_format', message)


def validate_turn_specs(turns):
    if not isinstance(turns, list) or not turns:
        raise FormatInputError('turns must be a nonempty array')
    plan = []
    seen = set()
    for index, item in enumerate(turns, start=1):
        if not isinstance(item, dict) or item.keys() != {'turn_id', 'speaker', 'seconds'}:
            raise FormatInputError(f'Turn {index} requires turn_id, speaker and seconds')
        turn_id, speaker, seconds = item['turn_id'], item['speaker'], item['seconds']
        if any(not isinstance(value, str) or not value.strip() for value in (turn_id, speaker)):
            raise FormatInputError(f'Turn {index} needs a turn identifier and speaker')
        if turn_id in seen:
            raise FormatInputError(f'Turn identifier is repeated: {turn_id}')
        if type(seconds) is not int or seconds <= 0:
            raise FormatInputError(f'Turn {index} needs positive integer seconds')
        plan.append(TurnSpec(turn_id, speaker, seconds))
        seen.add(turn_id)
    return TurnPlan(tuple(plan))

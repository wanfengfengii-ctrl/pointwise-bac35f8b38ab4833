from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class TurnSpec:
    turn_id: str
    speaker: str
    seconds: int


@dataclass(frozen=True)
class TurnPlan:
    turns: tuple[TurnSpec, ...]

    def find_turn(self, turn_id):
        return next((turn for turn in self.turns if turn.turn_id == turn_id), None)

    def next_after(self, turn_id):
        if turn_id is None:
            return self.turns[0] if self.turns else None
        for current, following in zip(self.turns, self.turns[1:]):
            if current.turn_id == turn_id:
                return following
        return None

    def to_payload(self):
        return [asdict(turn) for turn in self.turns]

    @classmethod
    def from_payload(cls, turns):
        return cls(tuple(TurnSpec(**turn) for turn in turns))

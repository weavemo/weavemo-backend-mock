"""Pure, isolated simulation primitives. No database or wall-clock access."""
from dataclasses import dataclass, field
from random import Random

MAX_USERS = 10_000
MAX_HOURS = 365 * 24
MAX_BALANCE = 2**53 - 1


def integer(value: int, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('integer out of bounds')
    return value


@dataclass
class VirtualUser:
    virtual_id: int
    tokens: int = 0
    inventory: dict[str, int] = field(default_factory=dict)
    species: set[str] = field(default_factory=set)

    def change_tokens(self, delta: int) -> None:
        integer(delta, -MAX_BALANCE, MAX_BALANCE)
        self.tokens = integer(self.tokens + delta, 0, MAX_BALANCE)


class Simulation:
    def __init__(self, user_count: int, seed: int = 0):
        integer(user_count, 1, MAX_USERS)
        self.seed = integer(seed, 0, 2**32 - 1)
        self.random = Random(self.seed)
        self.elapsed_hours = 0
        self.users = [VirtualUser(i) for i in range(user_count)]

    def advance_clock(self, hours: int) -> None:
        """Clock only; gameplay transitions are added in later stages."""
        integer(hours, 1, MAX_HOURS)
        self.elapsed_hours = integer(self.elapsed_hours + hours, 0, MAX_HOURS)

    def snapshot(self) -> dict:
        return {'seed': self.seed, 'elapsed_hours': self.elapsed_hours,
                'user_count': len(self.users), 'tokens': sum(u.tokens for u in self.users)}

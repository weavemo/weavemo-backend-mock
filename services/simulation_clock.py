"""Bounded, deterministic virtual event clock; no external I/O."""
from dataclasses import dataclass, field
from heapq import heappush, heappop
from services.world_simulation import Simulation, integer, MAX_HOURS

MAX_PENDING = 100_000

@dataclass(order=True, frozen=True)
class Event:
    hour: int
    sequence: int
    user_id: int = field(compare=False)
    kind: str = field(compare=False)

class EventClock:
    def __init__(self, simulation: Simulation):
        self.simulation = simulation
        self._queue = []
        self._keys = set()
        self._sequence = 0

    def schedule(self, hour: int, user_id: int, kind: str = 'visit') -> Event:
        integer(hour, self.simulation.elapsed_hours + 1, MAX_HOURS)
        integer(user_id, 0, len(self.simulation.users)-1)
        if not isinstance(kind, str) or not kind or len(kind)>64:
            raise ValueError('invalid event kind')
        key = (hour, user_id, kind)
        if key in self._keys or len(self._queue) >= MAX_PENDING:
            raise ValueError('duplicate event or queue full')
        event = Event(hour, self._sequence, user_id, kind)
        self._sequence += 1
        self._keys.add(key)
        heappush(self._queue, event)
        return event

    def advance(self, hours: int) -> list[Event]:
        integer(hours, 1, MAX_HOURS)
        target = integer(self.simulation.elapsed_hours + hours, 0, MAX_HOURS)
        events = []
        while self._queue and self._queue[0].hour <= target:
            event = heappop(self._queue)
            self._keys.remove((event.hour, event.user_id, event.kind))
            events.append(event)
        self.simulation.advance_clock(hours)
        return events

    def schedule_visits(self, user_id: int, days: int, hours_of_day: tuple[int, ...], weekdays: tuple[int, ...] = tuple(range(7))) -> int:
        """Day zero is Monday; hour 24 denotes the end of a virtual day."""
        integer(user_id, 0, len(self.simulation.users)-1)
        integer(days, 1, 365)
        for hour in hours_of_day:
            integer(hour, 1, 24)
        for day in weekdays:
            integer(day, 0, 6)
        if len(set(hours_of_day)) != len(hours_of_day) or len(set(weekdays)) != len(weekdays):
            raise ValueError('duplicate schedule slot')
        start = self.simulation.elapsed_hours
        end = integer(start + days*24, 0, MAX_HOURS)
        slots = [d*24+h for d in range(start//24, (end+23)//24) if d%7 in weekdays for h in sorted(hours_of_day) if start < d*24+h <= end]
        if len(self._queue)+len(slots)>MAX_PENDING or any((h,user_id,'visit') in self._keys for h in slots):
            raise ValueError('duplicate event or queue full')
        for h in slots:
            self.schedule(h,user_id)
        return len(slots)

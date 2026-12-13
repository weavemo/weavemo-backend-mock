"""Read-only World V2 API response contracts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


WorldState = Literal[
    "first_egg",
    "egg",
    "growing",
    "ready",
    "traveling",
    "arrival_choice",
    "settled",
    "failed",
]

WorldEntry = Literal[
    "first_egg",
    "egg",
    "growing",
    "ready",
    "traveling",
    "arrival_choice",
    "settled",
    "failed",
    "hub",
]

CycleStatus = Literal["idle", "raising", "traveling"]

DestinationKey = Literal[
    "airplane",
    "train_station",
    "cruise_ship",
    "barn",
    "lighthouse",
    "hanok",
    "observatory",
    "windmill",
]


class WorldCycleCompanion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lifecycle_id: UUID
    stage: Literal["egg", "hatched", "grown"]
    species_key: str | None
    growth_phase: int = Field(ge=1, le=6, strict=True)
    energy: float | None = Field(
        ge=0,
        le=100,
        strict=True,
        allow_inf_nan=False,
    )
    ready_at: datetime | None

    @model_validator(mode="after")
    def validate_companion(self):
        if self.stage == "egg":
            if self.species_key is not None:
                raise ValueError("Egg species must remain hidden")
        elif not self.species_key or not self.species_key.strip():
            raise ValueError("Missing companion species")

        return self


class WorldCycleJourney(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    region: int = Field(ge=1, le=8, strict=True)
    distance: float = Field(
        ge=0,
        le=18,
        strict=True,
        allow_inf_nan=False,
    )
    status: Literal["active"]
    destination_key: DestinationKey | None
    discovered_at: datetime | None
    decision: Literal["settled", "continued"] | None

    @model_validator(mode="after")
    def validate_arrival(self):
        if self.discovered_at is not None:
            if self.destination_key is None:
                raise ValueError("Discovered destination is missing")

        if self.decision is not None:
            if self.discovered_at is None:
                raise ValueError("Decision without discovery")

        return self


class WorldCycleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(strict=True)
    state: WorldState
    entry: WorldEntry
    has_first_settlement: bool = Field(strict=True)
    cycle_status: CycleStatus
    revision: int = Field(ge=0, strict=True)

    free_egg_used: bool = Field(strict=True)
    can_claim_free_egg: bool = Field(strict=True)
    can_purchase_egg: bool = Field(strict=True)

    sanctuary_count: int = Field(ge=0, le=8, strict=True)
    resident_bird_count: int = Field(ge=0, strict=True)
    collected_species_count: int = Field(ge=0, strict=True)

    active_lifecycle_id: UUID | None
    companion: WorldCycleCompanion | None
    journey: WorldCycleJourney | None

    server_now: datetime

    @model_validator(mode="after")
    def validate_cycle(self):
        has_settlement = self.sanctuary_count > 0

        if self.has_first_settlement != has_settlement:
            raise ValueError("Settlement flag mismatch")

        expected_entry = "hub" if has_settlement else self.state

        if self.entry != expected_entry:
            raise ValueError("World entry mismatch")

        if self.collected_species_count > self.resident_bird_count:
            raise ValueError("Species count exceeds resident count")

        if self.can_claim_free_egg and self.can_purchase_egg:
            raise ValueError("Conflicting egg acquisition options")

        if not self.enabled:
            if self.can_claim_free_egg or self.can_purchase_egg:
                raise ValueError("Disabled world permits acquisition")

        if self.cycle_status == "idle":
            if self.active_lifecycle_id is not None:
                raise ValueError("Idle cycle has active lifecycle")

            if self.companion is not None or self.journey is not None:
                raise ValueError("Idle cycle has active records")

            if self.state not in ("first_egg", "settled", "failed"):
                raise ValueError("Invalid idle state")

        else:
            if not self.free_egg_used:
                raise ValueError("Active cycle without egg history")

            if self.active_lifecycle_id is None:
                raise ValueError("Missing active lifecycle")

            if self.companion is None:
                raise ValueError("Missing active companion")

            if self.companion.lifecycle_id != self.active_lifecycle_id:
                raise ValueError("Active lifecycle mismatch")

            if self.can_claim_free_egg or self.can_purchase_egg:
                raise ValueError("Active cycle permits another egg")

        if self.cycle_status == "raising":
            if self.journey is not None:
                raise ValueError("Raising cycle has active journey")

            if self.state not in ("egg", "growing", "ready", "failed"):
                raise ValueError("Invalid raising state")

        if self.cycle_status == "traveling":
            if self.journey is None:
                raise ValueError("Traveling cycle has no journey")

            if self.state not in ("traveling", "arrival_choice"):
                raise ValueError("Invalid traveling state")

            if (
                self.companion.stage != "grown"
                or self.companion.growth_phase != 6
            ):
                raise ValueError("Traveling companion is not adult")

            awaiting_choice = (
                self.journey.discovered_at is not None
                and self.journey.decision is None
            )

            if awaiting_choice != (self.state == "arrival_choice"):
                raise ValueError("Arrival choice mismatch")

        if self.state == "egg" and self.companion.stage != "egg":
            raise ValueError("Egg state mismatch")

        if self.state == "growing" and self.companion.stage == "egg":
            raise ValueError("Growing state mismatch")

        if self.state == "ready":
            if (
                self.companion.stage != "grown"
                or self.companion.growth_phase != 6
                or self.companion.ready_at is None
                or self.companion.energy is None
            ):
                raise ValueError("Invalid ready companion")

        if self.state == "first_egg" and self.free_egg_used:
            raise ValueError("First egg already used")

        if self.state == "settled" and not has_settlement:
            raise ValueError("Settled state without sanctuary")

        if self.can_claim_free_egg:
            if self.state != "first_egg" or self.free_egg_used:
                raise ValueError("Invalid free egg eligibility")

        if self.can_purchase_egg:
            if (
                self.state not in ("settled", "failed")
                or not self.free_egg_used
                or self.cycle_status != "idle"
            ):
                raise ValueError("Invalid egg purchase eligibility")

        return self

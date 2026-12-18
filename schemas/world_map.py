"""Read-only World V2 map response contracts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from schemas.world_cycle import DestinationKey


CATALOG = (
    ("airplane", "airplane"),
    ("train_station", "station"),
    ("cruise_ship", "cruise"),
    ("barn", "barn"),
    ("lighthouse", "lighthouse"),
    ("hanok", "hanok"),
    ("observatory", "observatory"),
    ("windmill", "windmill"),
)


class MapModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MapDestination(MapModel):
    destination_key: DestinationKey
    decor_key: str
    name_ko: str = Field(min_length=1)
    name_en: str = Field(min_length=1)
    sort_order: int = Field(ge=1, le=8, strict=True)
    settled: bool = Field(strict=True)


class ResidentBird(MapModel):
    lifecycle_id: UUID
    species_key: str = Field(min_length=1)
    nickname: str | None
    growth_phase: int = Field(ge=6, le=6, strict=True)
    settled_at: datetime


class MapSanctuary(MapModel):
    sanctuary_id: UUID
    destination_key: DestinationKey
    discovered_at: datetime
    settled_at: datetime
    residents: list[ResidentBird]
    restoration: None
    sanctuary_level: None

    @model_validator(mode="after")
    def validate_sanctuary(self):
        if self.settled_at < self.discovered_at:
            raise ValueError("Invalid settlement chronology")

        if not self.residents:
            raise ValueError("Sanctuary has no resident birds")

        return self


class MapArrival(MapModel):
    region: int = Field(ge=1, le=8, strict=True)
    destination_key: DestinationKey
    discovered_at: datetime
    decision: Literal["settled", "continued"] | None
    decided_at: datetime | None

    @model_validator(mode="after")
    def validate_arrival(self):
        if (self.decision is None) != (self.decided_at is None):
            raise ValueError("Arrival decision mismatch")

        if self.decided_at is not None:
            if self.decided_at < self.discovered_at:
                raise ValueError("Invalid arrival chronology")

        return self


class CompletedJourney(MapModel):
    journey_id: UUID
    lifecycle_id: UUID
    region: int = Field(ge=1, le=8, strict=True)
    distance: float = Field(
        ge=0,
        le=18,
        strict=True,
        allow_inf_nan=False,
    )
    started_at: datetime
    completed_at: datetime
    arrivals: list[MapArrival]

    @model_validator(mode="after")
    def validate_journey(self):
        if self.completed_at < self.started_at:
            raise ValueError("Invalid journey chronology")

        regions = [a.region for a in self.arrivals]

        if regions != sorted(set(regions)):
            raise ValueError("Duplicate or unordered arrivals")

        if any(region > self.region for region in regions):
            raise ValueError("Arrival exceeds journey region")

        return self


class WorldMapResponse(MapModel):
    schema_version: int = Field(ge=1, le=1, strict=True)
    enabled: bool = Field(strict=True)
    map_unlocked: bool = Field(strict=True)

    sanctuary_count: int = Field(ge=0, le=8, strict=True)
    resident_bird_count: int = Field(ge=0, strict=True)
    collected_species_count: int = Field(ge=0, strict=True)

    destinations: list[MapDestination]
    sanctuaries: list[MapSanctuary]
    completed_journeys: list[CompletedJourney]

    exploration_eligibility: None
    server_now: datetime

    @model_validator(mode="after")
    def validate_map(self):
        if len(self.destinations) != 8:
            raise ValueError("Invalid destination catalog size")

        for index, destination in enumerate(self.destinations):
            expected = CATALOG[index]

            if (
                destination.sort_order != index + 1
                or destination.destination_key != expected[0]
                or destination.decor_key != expected[1]
            ):
                raise ValueError("Destination catalog mismatch")

        owned = [s.destination_key for s in self.sanctuaries]
        sanctuary_ids = [s.sanctuary_id for s in self.sanctuaries]

        if len(owned) != len(set(owned)):
            raise ValueError("Duplicate sanctuary destination")

        if len(sanctuary_ids) != len(set(sanctuary_ids)):
            raise ValueError("Duplicate sanctuary ID")

        if self.sanctuary_count != len(owned):
            raise ValueError("Sanctuary count mismatch")

        if self.map_unlocked != (
            self.enabled and self.sanctuary_count > 0
        ):
            raise ValueError("Map unlock mismatch")

        for destination in self.destinations:
            if destination.settled != (
                destination.destination_key in owned
            ):
                raise ValueError("Destination ownership mismatch")

        residents = [
            bird
            for sanctuary in self.sanctuaries
            for bird in sanctuary.residents
        ]

        resident_ids = [bird.lifecycle_id for bird in residents]

        if len(resident_ids) != len(set(resident_ids)):
            raise ValueError("Duplicate resident bird")

        if self.resident_bird_count != len(residents):
            raise ValueError("Resident count mismatch")

        species = {bird.species_key for bird in residents}

        if self.collected_species_count != len(species):
            raise ValueError("Species count mismatch")

        journey_ids = [
            journey.journey_id
            for journey in self.completed_journeys
        ]

        if len(journey_ids) != len(set(journey_ids)):
            raise ValueError("Duplicate journey")

        for journey in self.completed_journeys:
            if journey.lifecycle_id not in resident_ids:
                raise ValueError("Completed journey has no resident")

            for arrival in journey.arrivals:
                expected = CATALOG[arrival.region - 1][0]

                if arrival.destination_key != expected:
                    raise ValueError("Arrival destination mismatch")

        return self

from dataclasses import dataclass
from datetime import datetime
from typing import List
from ..schemas import (
    VoltageLevel,
    InstallationType,
    GroundType,
    EarthingType,
    CableType,
)


@dataclass(frozen=True)
class CableSelectionEntity:
    type: CableType
    quantity: int


@dataclass
class CableRouteRequest:
    project_name: str
    from_lat: float
    from_lon: float
    to_lat: float
    to_lon: float
    voltage_level: VoltageLevel
    installation_type: InstallationType
    ebr_code: str
    ama_code: str | None
    ground_type: GroundType
    cables: List[CableSelectionEntity]
    earthing_type: EarthingType
    include_reserve_duct: bool
    notes: str | None


@dataclass
class TrenchConfig:
    with_ducts: bool
    num_ducts: int
    has_reserve_duct: bool
    earthing_type: EarthingType


@dataclass
class DrawingJobEntity:
    id: str
    request: CableRouteRequest
    status: str
    created_at: datetime
    updated_at: datetime
    file_path: str | None = None
    error_message: str | None = None

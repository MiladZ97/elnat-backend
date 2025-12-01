from pydantic import BaseModel, Field, HttpUrl
from typing import Literal, List
from datetime import datetime


VoltageLevel = Literal["0.4 kV", "10 kV", "20 kV", "24 kV"]
InstallationType = Literal["Markkabel", "Kanalisation", "Schakt med kabel", "Endast schakt"]
GroundType = Literal["Åkermark", "Grönyta", "Körbana", "Gångbana"]
CableType = Literal[
    "N1XV 4G16 0.4 kV",
    "N1XV 4G95 0.4 kV",
    "AXQJ 3x95 10 kV",
    "AXQJ 3x150 10 kV",
    "AXQJ 3x240 20 kV",
    "AXQJ 3x240 24 kV",
]
EarthingType = Literal[
    "Ingen separat jordlina",
    "Cu 25 mm²",
    "Cu 50 mm²",
    "Bandjord Cu 30x3 mm",
]


class CableSelection(BaseModel):
    type: CableType
    quantity: int = Field(gt=0)


class CableRouteInput(BaseModel):
    projectName: str

    # NYTT: lat/lon i WGS84 från appen
    fromLat: float
    fromLon: float
    toLat: float
    toLon: float

    voltageLevel: VoltageLevel | None = None
    installationType: InstallationType

    ebrCode: str
    amaCode: str | None = None

    groundType: GroundType
    cables: List[CableSelection] | None = None
    earthingType: EarthingType | None = None
    includeReserveDuct: bool = True

    notes: str | None = None


DrawingStatus = Literal["pending", "processing", "completed", "failed"]


class DrawingJob(BaseModel):
    id: str
    status: DrawingStatus
    createdAt: datetime
    updatedAt: datetime
    downloadUrl: HttpUrl | None = None
    errorMessage: str | None = None

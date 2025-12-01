from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from datetime import datetime

from .config import settings
from . import schemas
from .domain.models import CableRouteRequest, CableSelectionEntity
from .repositories.job_repository import InMemoryJobRepository, JobRepository
from .services.drawing_generator import EzDxfDrawingGenerator, DrawingGenerator
from .storage.file_storage import LocalFileStorage, FileStorage
from .services.ai_text_service import NoopAiTextService, AiTextService, OpenAiTextService
from .services.job_service import JobService

app = FastAPI(title="Elnät ritnings-API", version="0.1.0")

# CORS för att frontend (Expo dev) ska kunna anropa API:t
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # skärp detta i produktion
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files för genererade ritningar
app.mount("/files", StaticFiles(directory=str(settings.storage_dir)), name="files")


# --- Dependency injection ----------------------------------------------------


def get_job_repo() -> JobRepository:
    # I framtiden kan du byta till DBRepository här.
    return InMemoryJobRepository()


def get_file_storage() -> FileStorage:
    return LocalFileStorage()


def get_drawing_generator() -> DrawingGenerator:
    return EzDxfDrawingGenerator()


def get_ai_text_service() -> AiTextService:
    # Byt till OpenAiTextService() om du vill använda LLM
    # return OpenAiTextService()
    return NoopAiTextService()


def get_job_service(
    repo: JobRepository = Depends(get_job_repo),
    drawing_gen: DrawingGenerator = Depends(get_drawing_generator),
    storage: FileStorage = Depends(get_file_storage),
    ai_service: AiTextService = Depends(get_ai_text_service),
) -> JobService:
    return JobService(
        job_repo=repo,
        drawing_generator=drawing_gen,
        file_storage=storage,
        ai_text_service=ai_service,
    )


# --- Routes ------------------------------------------------------------------


@app.post(f"{settings.api_v1_prefix}/drawings", response_model=schemas.DrawingJob)
def create_drawing_job(
    payload: schemas.CableRouteInput,
    service: JobService = Depends(get_job_service),
):
    """
    Tar emot data från Expo-frontenden, kör regler + ritningsgenerator,
    och returnerar ett DrawingJob med downloadUrl till DXF-filen.
    """
    
    request = CableRouteRequest(
        project_name=payload.projectName,
        from_lat=payload.fromLat,
        from_lon=payload.fromLon,
        to_lat=payload.toLat,
        to_lon=payload.toLon,
        voltage_level=payload.voltageLevel,
        installation_type=payload.installationType,
        ebr_code=payload.ebrCode,
        ama_code=payload.amaCode,
        ground_type=payload.groundType,
        cables=[
            CableSelectionEntity(type=c.type, quantity=c.quantity)
            for c in payload.cables
        ],
        earthing_type=payload.earthingType,
        include_reserve_duct=payload.includeReserveDuct,
        notes=payload.notes,
    )

    try:
        print(request, "HERE")
        job_entity = service.create_job(request)
    except Exception as exc:
        # job_service sätter status=failed, vi rapporterar fel till klient
        raise HTTPException(status_code=500, detail=str(exc))

    # Bygg DrawingJob-schema
    download_url = (
        service.file_storage.get_public_url(job_entity.file_path)
        if job_entity.file_path
        else None
    )
    
    print(download_url, "HERE")

    return schemas.DrawingJob(
        id=job_entity.id,
        status=job_entity.status,  # type: ignore[arg-type]
        createdAt=job_entity.created_at,
        updatedAt=job_entity.updated_at,
        downloadUrl=download_url,
        errorMessage=job_entity.error_message,
    )


@app.get(f"{settings.api_v1_prefix}/drawings/{{job_id}}", response_model=schemas.DrawingJob)
def get_drawing_job(
    job_id: str,
    service: JobService = Depends(get_job_service),
):
    job = service.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    download_url = (
        service.file_storage.get_public_url(job.file_path)
        if job.file_path
        else None
    )

    return schemas.DrawingJob(
        id=job.id,
        status=job.status,  # type: ignore[arg-type]
        createdAt=job.created_at,
        updatedAt=job.updated_at,
        downloadUrl=download_url,
        errorMessage=job.error_message,
    )

import uuid
from datetime import datetime
from ..domain.models import (
    DrawingJobEntity,
    CableRouteRequest,
)
from ..domain.rules import calculate_trench_config
from ..repositories.job_repository import JobRepository
from ..storage.file_storage import FileStorage
from .drawing_generator import DrawingGenerator
from .ai_text_service import AiTextService


class JobService:
    """
    Orkestrerar hela flödet:
    1. Skapar jobb-entity.
    2. Beräknar schakt-/rörkonfiguration.
    3. Anropar ritningsgenerator för DXF.
    4. Sparar DXF i storage.
    5. Uppdaterar jobbstatus och returnerar entity.
    """

    def __init__(
        self,
        job_repo: JobRepository,
        drawing_generator: DrawingGenerator,
        file_storage: FileStorage,
        ai_text_service: AiTextService,
    ):
        self.job_repo = job_repo
        self.drawing_generator = drawing_generator
        self.file_storage = file_storage
        self.ai_text_service = ai_text_service

    def create_job(self, request: CableRouteRequest) -> DrawingJobEntity:
        job_id = str(uuid.uuid4())
        now = datetime.now()

        job = DrawingJobEntity(
            id=job_id,
            request=request,
            status="processing",
            created_at=now,
            updated_at=now,
        )
        self.job_repo.save(job)

        try:
            # 1. Beräkna konfiguration
            trench_config = calculate_trench_config(request)

            # 2. Generera DXF
            dxf_bytes = self.drawing_generator.generate(job_id, request, trench_config)

            # (Valfritt) generera AI-beskrivning – kan läggas som textfil eller metadata
            # description = self.ai_text_service.generate_description(request, trench_config)
            description = "Projekt beskrivning"
            # För enkelhet lägger vi in den som separat .txt-fil
            txt_rel_path = f"{job_id}/description.txt"
            self.file_storage.save_bytes(txt_rel_path, description.encode("utf-8"))

            # 3. Spara DXF
            rel_path = f"{job_id}/drawing.dxf"
            self.file_storage.save_bytes(rel_path, dxf_bytes)

            job.file_path = rel_path
            job.status = "completed"
            job.updated_at = datetime.now()

            self.job_repo.save(job)
            return job
        except Exception as exc:  # fångar fel men låter API:t returnera info
            job.status = "failed"
            job.error_message = str(exc)
            job.updated_at = datetime.now()
            self.job_repo.save(job)
            raise

        return job

    def get_job(self, job_id: str) -> DrawingJobEntity | None:
        return self.job_repo.get(job_id)

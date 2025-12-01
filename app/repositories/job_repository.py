from abc import ABC, abstractmethod
from typing import Dict
from ..domain.models import DrawingJobEntity


class JobRepository(ABC):
    @abstractmethod
    def save(self, job: DrawingJobEntity) -> None: ...
    @abstractmethod
    def get(self, job_id: str) -> DrawingJobEntity | None: ...


class InMemoryJobRepository(JobRepository):
    """
    MVP-implementation. Byt senare mot databas (PostgreSQL etc).
    """

    def __init__(self):
        self._store: Dict[str, DrawingJobEntity] = {}

    def save(self, job: DrawingJobEntity) -> None:
        self._store[job.id] = job

    def get(self, job_id: str) -> DrawingJobEntity | None:
        return self._store.get(job_id)

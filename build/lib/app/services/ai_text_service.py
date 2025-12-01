# app/services/ai_text_service.py
from abc import ABC, abstractmethod

from ..domain.models import CableRouteRequest, TrenchConfig
from ..config import settings

# Förberett stöd för OpenAI, men modulen är valfri
try:
    import openai  # type: ignore[import]
    HAVE_OPENAI = True
except ImportError:
    openai = None  # type: ignore[assignment]
    HAVE_OPENAI = False


class AiTextService(ABC):
    @abstractmethod
    def generate_description(
        self, request: CableRouteRequest, config: TrenchConfig
    ) -> str:
        """
        Genererar en kort teknisk beskrivning som kan användas i ritning / handlingar.
        """
        ...


class NoopAiTextService(AiTextService):
    """Fallback om man inte vill använda extern LLM."""

    def generate_description(self, request: CableRouteRequest, config: TrenchConfig) -> str:
        num_cables = sum(c.quantity for c in request.cables)
        cable_str = ", ".join(f"{c.quantity}x {c.type}" for c in request.cables)

        return (
            f"Kabelschakt enligt EBR {request.ebr_code} i {request.ground_type}. "
            f"{num_cables} st kablar ({cable_str}), "
            f"{'med' if config.with_ducts else 'utan'} skyddsrör "
            f"(antal rör: {config.num_ducts}, reservrör: {'ja' if config.has_reserve_duct else 'nej'}), "
            f"jordningstyp: {config.earthing_type}."
        )


class OpenAiTextService(AiTextService):
    """
    Exempel på integration med OpenAI.
    Kräver:
      - `pip install openai`
      - att du sätter OPENAI_API_KEY i .env
    """

    def __init__(self) -> None:
        if not HAVE_OPENAI:
            raise RuntimeError(
                "openai-paketet är inte installerat. Kör 'pip install openai' om du vill använda detta."
            )
        if not settings.openai_api_key:
            raise RuntimeError(
                "OPENAI_API_KEY saknas i miljövariablerna. Lägg till den i .env om du vill använda OpenAI."
            )

        openai.api_key = settings.openai_api_key  # type: ignore[assignment]

    def generate_description(
        self, request: CableRouteRequest, config: TrenchConfig
    ) -> str:
        num_cables = sum(c.quantity for c in request.cables)
        cable_str = ", ".join(f"{c.quantity}x {c.type}" for c in request.cables)

        prompt = (
            "Skriv en kort teknisk beskrivning (1–3 meningar) på svenska av ett "
            "kabelschakt för ett elnätsprojekt enligt EBR/AMA.\n\n"
            f"Projekt: {request.project_name}\n"
            f"Spänning: {request.voltage_level}\n"
            f"Marktyp: {request.ground_type}\n"
            f"Kablar: {cable_str} (totalt {num_cables} st)\n"
            f"EBR-kod: {request.ebr_code}\n"
            f"AMA-kod: {request.ama_code or '-'}\n"
            f"Schakt med rör: {'ja' if config.with_ducts else 'nej'}\n"
            f"Antal rör: {config.num_ducts}, reservrör: {'ja' if config.has_reserve_duct else 'nej'}\n"
            f"Jordning: {config.earthing_type}\n"
        )

        # Anpassa till exakt OpenAI-klientversion du använder
        response = openai.ChatCompletion.create(  # type: ignore[call-arg]
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=150,
        )
        return response.choices[0].message["content"].strip()  # type: ignore[index]

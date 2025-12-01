from .models import CableRouteRequest, TrenchConfig
from ..schemas import GroundType, InstallationType


def should_use_ducts(ground_type: GroundType, installation_type: InstallationType) -> bool:
    """
    Regler:
    - Körbana och Gångbana -> normalt rör/kanalisation
    - Ren kanalisation-installationstyp -> rör
    - Åkermark/Grönyta -> normalt direktförlagd kabel (utan rör)
    """
    if installation_type == "Kanalisation":
        return True
    if ground_type in ("Körbana", "Gångbana"):
        return True
    return False


def should_have_reserve_duct(
    request: CableRouteRequest,
    ducts_used: bool,
) -> bool:
    """
    Enkel regel:
    - Om kunden kryssat i include_reserve_duct och vi ändå använder rör -> ja
    - Annars nej
    Du kan senare bygga in mer avancerade regler (t.ex. alltid reservrör för >0.4 kV i hårdgjorda ytor).
    """
    if not ducts_used:
        return False
    return request.include_reserve_duct


def calculate_trench_config(request: CableRouteRequest) -> TrenchConfig:
    ducts = should_use_ducts(request.ground_type, request.installation_type)

    total_cables = sum(c.quantity for c in request.cables)
    reserve = should_have_reserve_duct(request, ducts)

    num_ducts = total_cables
    if reserve:
        num_ducts += 1

    return TrenchConfig(
        with_ducts=ducts,
        num_ducts=num_ducts,
        has_reserve_duct=reserve,
        earthing_type=request.earthing_type,
    )

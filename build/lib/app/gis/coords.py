from dataclasses import dataclass
import re
from typing import Tuple


@dataclass(frozen=True)
class XY:
    x: float
    y: float


COORD_PATTERN = re.compile(
    r"[Xx]\s*[:=]\s*(?P<x>-?\d+(\.\d+)?)\s*[,; ]+\s*[Yy]\s*[:=]\s*(?P<y>-?\d+(\.\d+)?)"
)


def parse_xy(coord_str: str) -> XY:
    """
    Förväntar sig strängar typ:
      'X: 6591230, Y: 163245'
      'x=6591230 y=163245'
    Returnerar XY(x, y) i samma koordinatsystem (t.ex. SWEREF-metrar).
    Om parsning misslyckas kastas ValueError.
    """
    m = COORD_PATTERN.search(coord_str)
    if not m:
        raise ValueError(f"Could not parse coordinate string: '{coord_str}'")
    x = float(m.group("x"))
    y = float(m.group("y"))
    return XY(x=x, y=y)


def line_from_coords(from_str: str, to_str: str) -> Tuple[XY, XY]:
    return parse_xy(from_str), parse_xy(to_str)

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Tuple

from shapely.geometry import LineString, Point
import geopandas as gpd

import ezdxf
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Vec2

from ..domain.models import CableRouteRequest, TrenchConfig
from ..gis.coords import line_from_coords, XY
from ..gis.map_background import MapBackgroundGenerator, MapBackgroundConfig
from ..gis.road_routing import route_along_roads_wgs84
from ..config import settings


class DrawingGenerator(ABC):
    @abstractmethod
    def generate(
        self, job_id: str, request: CableRouteRequest, config: TrenchConfig
    ) -> bytes:
        """Returnerar DXF-data som bytes."""


class EzDxfDrawingGenerator(DrawingGenerator):
    """
    DXF-generator med:
    - verkliga koordinater från from/to
    - bakgrundskarta som PNG (referens)
    - schaktlinje offset vid körbana/gångbana
    - olika färger för schakt med/utan rör
    """

    def __init__(self) -> None:
        self.map_bg = MapBackgroundGenerator(MapBackgroundConfig())

    # ---------------- Hjälpare ----------------

    @staticmethod
    def _offset_line(start: XY, end: XY, offset: float) -> Tuple[XY, XY]:
        """
        Offset a line perpendicular by 'offset' meters.
        Positive offset = one side, negative = other side.
        """
        v = Vec2(end.x - start.x, end.y - start.y)
        if v.magnitude == 0:
            return start, end

        # Perpendicular vector to (vx, vy) is (-vy, vx)
        perp = Vec2(-v.y, v.x)
        n = perp.normalize() * offset

        s2 = XY(x=start.x + n.x, y=start.y + n.y)
        e2 = XY(x=end.x + n.x, y=end.y + n.y)
        return s2, e2

    # ---------------- Huvudmetod ---------------

    def generate(
        self, job_id: str, request: CableRouteRequest, config: TrenchConfig
    ) -> bytes:
        """
        Genererar en DXF-ritning:
        - Input: lat/lon (WGS84) i request
        - Routar längs vägar (OSM) där det går
        - Projicerar till EPSG:3857 (meter) för DXF och bakgrundskarta
        - Schaktlinje offsettas vid Körbana/Gångbana
        """

        # 1. Läs lat/lon från request (anpassa fältnamn efter din domain-modell)
        start_lat = request.from_lat
        start_lon = request.from_lon
        end_lat = request.to_lat
        end_lon = request.to_lon

        # 2. Försök routa längs vägar (WGS84) → 3857
        try:
            route_coords_3857 = route_along_roads_wgs84(
                start_lat, start_lon, end_lat, end_lon
            )
            print(f"[INFO] Routed along roads, {len(route_coords_3857)} points")
        except Exception as e:
            print(f"[WARN] Road routing failed, using straight line instead: {e}")
            # fallback: rak linje WGS84 → 3857
            line_wgs = LineString([(start_lon, start_lat), (end_lon, end_lat)])
            gdf_line = gpd.GeoSeries([line_wgs], crs="EPSG:4326")
            line_3857 = gdf_line.to_crs(epsg=3857)[0]
            route_coords_3857 = [(float(x), float(y)) for x, y in line_3857.coords]

        # 2b. Lägg till dina exakta from/to-punkter i samma CRS (3857)
        pts_wgs = gpd.GeoSeries(
            [Point(start_lon, start_lat), Point(end_lon, end_lat)],
            crs="EPSG:4326",
        )
        pts_3857 = pts_wgs.to_crs(epsg=3857)
        start_3857 = (float(pts_3857.iloc[0].x), float(pts_3857.iloc[0].y))
        end_3857 = (float(pts_3857.iloc[1].x), float(pts_3857.iloc[1].y))

        # Bygg slutlig geometri:
        # dina from/to-punkter + rutten längs vägarna
        full_route_coords_3857 = [start_3857, *route_coords_3857, end_3857]

        center_line = LineString(full_route_coords_3857)

        # 3. Bakgrundskarta (best effort, WGS84 → 3857 i map_background)
        bg_rel_path = None
        bbox = None
        try:
            bg_rel_path, bbox = self.map_bg.generate_for_line_wgs84(
                job_id, start_lat, start_lon, end_lat, end_lon
            )
            print(f"[INFO] Background map created at {bg_rel_path}")
        except Exception as e:
            print(f"[WARN] Failed to generate background map for job {job_id}: {e}")

        # 4. Skapa DXF
        doc = ezdxf.new(dxfversion="R2010")
        msp = doc.modelspace()

        doc.layers.new("CABLE_CENTERLINE", dxfattribs={"color": 7})
        doc.layers.new("TRENCH_WITH_DUCT", dxfattribs={"color": 1})  # röd
        doc.layers.new("TRENCH_NO_DUCT", dxfattribs={"color": 3})    # grön
        doc.layers.new("ANNOTATION", dxfattribs={"color": 7})
        doc.layers.new("BACKGROUND", dxfattribs={"color": 8})

        # 5. Bakgrundsbild (om den finns)
        if bg_rel_path is not None and bbox is not None:
            bg_full_path: Path = settings.storage_dir / bg_rel_path
            if bg_full_path.exists():
                try:
                    image_def = doc.add_image_def(str(bg_full_path), (1, 1))
                    minx, miny, maxx, maxy = bbox
                    width = maxx - minx
                    height = maxy - miny
                    msp.add_image(
                        image_def,
                        insert=(minx, miny),
                        size_in_units=(width, height),
                        dxfattribs={"layer": "BACKGROUND"},
                    )
                except Exception as e:
                    print(f"[WARN] Could not attach background map: {e}")

        # 6. Schaktgeometri – offset vid Körbana/Gångbana (i 3857-meter)
        trench_coords_3857 = full_route_coords_3857
        if getattr(request, "ground_type", None) in ("Körbana", "Gångbana"):
            try:
                offset_geom = center_line.parallel_offset(2.0, "left")
                if offset_geom.geom_type == "MultiLineString":
                    offset_line = max(offset_geom, key=lambda g: g.length)
                else:
                    offset_line = offset_geom
                trench_coords_3857 = [
                    (float(x), float(y)) for x, y in offset_line.coords
                ]
            except Exception as e:
                print(f"[WARN] Failed to offset trench line, using centerline: {e}")
                trench_coords_3857 = full_route_coords_3857

        # 7. Rita kabelcenterlinje
        msp.add_lwpolyline(
            full_route_coords_3857,
            dxfattribs={"layer": "CABLE_CENTERLINE"},
        )

        # 8. Rita schaktlinje (med/utan rör)
        trench_layer = "TRENCH_WITH_DUCT" if config.with_ducts else "TRENCH_NO_DUCT"
        msp.add_lwpolyline(
            trench_coords_3857,
            dxfattribs={"layer": trench_layer},
        )

        # 9. Textinfo i mitten av rutten
        num_cables = sum(c.quantity for c in (request.cables or []))
        cable_str = ", ".join(f"{c.quantity}x {c.type}" for c in (request.cables or []))

        info_lines = [
            f"Projekt: {request.project_name}",
            f"Spänning: {getattr(request, 'voltage_level', '')}",
            f"EBR: {request.ebr_code}, AMA: {request.ama_code or '-'}",
            f"Marktyp: {getattr(request, 'ground_type', '')}",
            f"Kablar: {cable_str or '-'} (totalt {num_cables} st)",
            f"Schakt: {'med' if config.with_ducts else 'utan'} rör, antal rör: {config.num_ducts}",
            f"Reservrör: {'ja' if config.has_reserve_duct else 'nej'}",
            f"Jordning: {config.earthing_type}",
        ]

        mid_pt = center_line.interpolate(0.5, normalized=True)
        text_base_x = float(mid_pt.x)
        text_base_y = float(mid_pt.y) + 5.0

        for i, line in enumerate(info_lines):
            msp.add_text(
                line,
                dxfattribs={
                    "height": 2.5,
                    "layer": "ANNOTATION",
                    "insert": (text_base_x, text_base_y + i * 3),
                    "halign": 0,
                    "valign": 0,
                },
            )

        # 10. Spara till fil och returnera bytes
        job_dir = settings.storage_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = job_dir / "drawing.dxf"

        doc.saveas(tmp_path)
        data = tmp_path.read_bytes()
        return data




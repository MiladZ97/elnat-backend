from pathlib import Path
from abc import ABC, abstractmethod
from io import BytesIO
from typing import Tuple
import matplotlib.pyplot as plt
import contextily as cx

import ezdxf
from shapely.geometry import LineString, Point, MultiLineString
from shapely.ops import substring
import geopandas as gpd

from ..domain.models import CableRouteRequest, TrenchConfig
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

    def save_debug_preview_3857(
        self,
        job_id: str,
        cable_line_3857: LineString,
        trench_line_3857: LineString | None,
        bbox_3857: tuple[float, float, float, float] | None,
    ) -> None:
        """
        Skapar en debug-PNG där kabel- och schaktlinjen ritas ovanpå samma
        kartbakgrund (EPSG:3857) som används i DXF:en.
        """
        from ..config import settings

        # Om vi inte fick någon bbox från map_background – använd linjens bounds + lite padding
        if bbox_3857 is None:
            minx, miny, maxx, maxy = cable_line_3857.buffer(20).bounds
        else:
            minx, miny, maxx, maxy = bbox_3857

        fig, ax = plt.subplots(figsize=(8, 8))
        ax.set_xlim(minx, maxx)
        ax.set_ylim(miny, maxy)

        # 1) Bakgrundskarta
        try:
            cx.add_basemap(ax, crs="EPSG:3857", zoom=16)
        except Exception as e:
            print(f"[WARN] Could not load basemap in debug preview: {e}")

        # 2) Kabel (blå linje)
        gdf_cable = gpd.GeoSeries([cable_line_3857], crs="EPSG:3857")
        gdf_cable.plot(ax=ax, linewidth=2)

        # 3) Schakt (röd linje) om vi har en
        if trench_line_3857 is not None:
            gdf_trench = gpd.GeoSeries([trench_line_3857], crs="EPSG:3857")
            gdf_trench.plot(ax=ax, linewidth=2)

        ax.set_axis_off()

        out_dir = settings.storage_dir / job_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "debug_preview.png"

        fig.savefig(out_file, bbox_inches="tight", pad_inches=0, dpi=200)
        plt.close(fig)

        print(f"[DEBUG] Saved debug preview: {out_file}")

    # ---------------- Huvudmetod ---------------

    def generate(
        self, job_id: str, request: CableRouteRequest, config: TrenchConfig
    ) -> bytes:
        """
        Genererar en DXF-ritning:
        - Input: lat/lon (WGS84) i request
        - Routar längs vägar (OSM) där det går
        - Binder ihop exakt startpunkt med vägnätet och slutpunkt
        """

        start_lat = request.from_lat
        start_lon = request.from_lon
        end_lat = request.to_lat
        end_lon = request.to_lon

        cable_line_3857 = None

        # 1. Försök routa längs vägar
        try:
            # Nu returnerar denna funktion en färdig LineString i 3857
            cable_line_3857 = route_along_roads_wgs84(
                start_lat, start_lon, end_lat, end_lon
            )
            print(f"[INFO] Routed along roads successfully. Length: {cable_line_3857.length:.2f}m")
            
        except Exception as e:
            print(f"[WARN] Road routing failed, using straight line instead: {e}")
            # Fallback: rak linje WGS84 -> 3857
            line_wgs = LineString([(start_lon, start_lat), (end_lon, end_lat)])
            gdf_line = gpd.GeoSeries([line_wgs], crs="EPSG:4326")
            cable_line_3857 = gdf_line.to_crs(epsg=3857)[0]

        # Säkerställ att vi har en lista med koordinater för DXF
        full_route_coords_3857 = [
            (float(x), float(y)) for x, y in cable_line_3857.coords
        ]
        center_line = cable_line_3857

        # 2. Bakgrundskarta (best effort)
        bg_rel_path = None
        bbox = None
        try:
            bg_rel_path, bbox = self.map_bg.generate_for_line_wgs84(
                job_id, start_lat, start_lon, end_lat, end_lon
            )
        except Exception as e:
            print(f"[WARN] Failed to generate background map: {e}")

        # 3. Skapa DXF
        doc = ezdxf.new(dxfversion="R2010")
        msp = doc.modelspace()

        # Lagerkonfiguration
        doc.layers.new("CABLE_CENTERLINE", dxfattribs={"color": 7}) # Vit
        doc.layers.new("TRENCH_WITH_DUCT", dxfattribs={"color": 1}) # Röd
        doc.layers.new("TRENCH_NO_DUCT", dxfattribs={"color": 3})   # Grön
        doc.layers.new("ANNOTATION", dxfattribs={"color": 7})
        doc.layers.new("BACKGROUND", dxfattribs={"color": 8})

        # 4. Bakgrundsbild
        if bg_rel_path and bbox:
            bg_full_path: Path = settings.storage_dir / bg_rel_path
            if bg_full_path.exists():
                try:
                    image_def = doc.add_image_def(str(bg_full_path), (1, 1))
                    minx, miny, maxx, maxy = bbox
                    msp.add_image(
                        image_def,
                        insert=(minx, miny),
                        size_in_units=(maxx - minx, maxy - miny),
                        dxfattribs={"layer": "BACKGROUND"},
                    )
                except Exception as e:
                    print(f"[WARN] Could not attach background map: {e}")

        # 5. Schaktgeometri – offset vid Körbana/Gångbana
        trench_coords_3857 = list(full_route_coords_3857)
        
        # Om vi ska offsetta (lägga kabeln vid sidan av vägmitt)
        if getattr(request, "ground_type", None) in ("Körbana", "Gångbana"):
            try:
                # Förenkla linjen något för att undvika offset-fel vid skarpa hörn i OSM-data
                simplified_line = center_line.simplify(0.5, preserve_topology=True)
                
                # Parallel offset (2 meter till vänster)
                offset_geom = simplified_line.parallel_offset(2.0, "left", join_style=2, mitre_limit=10.0)
                
                if offset_geom.is_empty:
                     # Fallback om offset misslyckas (t.ex. väldigt kort linje)
                    offset_line = center_line
                elif isinstance(offset_geom, MultiLineString):
                    # Ibland blir offsetten uppdelad, ta den längsta delen
                    offset_line = max(offset_geom.geoms, key=lambda g: g.length)
                else:
                    offset_line = offset_geom

                # Se till att vi vänder linjen rätt om offset vänder riktningen (händer ibland i shapely)
                # Vi kollar avståndet mellan startpunkterna
                p1_orig = Point(full_route_coords_3857[0])
                p1_off = Point(offset_line.coords[0])
                p_last_off = Point(offset_line.coords[-1])
                
                # Om sista punkten på offset är närmare startpunkten än första punkten, vänd linjen
                if p1_orig.distance(p_last_off) < p1_orig.distance(p1_off):
                     offset_line = LineString(list(offset_line.coords)[::-1])

                trench_coords_3857 = [(float(x), float(y)) for x, y in offset_line.coords]

            except Exception as e:
                print(f"[WARN] Failed to offset trench line, using centerline: {e}")
                trench_coords_3857 = list(full_route_coords_3857)

        # 🔍 Bygg LineString för schakt (för debug + ev. mer logik senare)
        trench_line_3857 = LineString(trench_coords_3857)

        # 🔍 DEBUG: spara en PNG där vi ser kabel + schakt på kartan
        try:
            self.save_debug_preview_3857(
                job_id=job_id,
                cable_line_3857=center_line,
                trench_line_3857=trench_line_3857,
                bbox_3857=bbox,
            )
        except Exception as e:
            print(f"[WARN] Could not create debug preview: {e}")

        # 6. Rita kabelcenterlinje
        msp.add_lwpolyline(
            full_route_coords_3857,
            dxfattribs={"layer": "CABLE_CENTERLINE"},
        )

        # 7. Rita schaktlinje
        trench_layer = "TRENCH_WITH_DUCT" if config.with_ducts else "TRENCH_NO_DUCT"
        msp.add_lwpolyline(
            trench_coords_3857,
            dxfattribs={"layer": trench_layer},
        )

        # 8. Textinfo
        num_cables = sum(c.quantity for c in (request.cables or []))
        cable_str = ", ".join(f"{c.quantity}x {c.type}" for c in (request.cables or []))

        info_lines = [
            f"Projekt: {request.project_name}",
            f"Spänning: {getattr(request, 'voltage_level', '')}",
            f"Marktyp: {getattr(request, 'ground_type', '')}",
            f"Kablar: {cable_str or '-'} (totalt {num_cables} st)",
            f"Rör: {config.num_ducts} st ({'med' if config.with_ducts else 'utan'} rör)",
        ]

        # Placera texten nära mitten av linjen
        mid_pt = center_line.interpolate(0.5, normalized=True)
        text_x, text_y = mid_pt.x, mid_pt.y + 5.0

        for i, line in enumerate(info_lines):
            msp.add_text(
                line,
                dxfattribs={
                    "height": 2.5,
                    "layer": "ANNOTATION",
                    "insert": (text_x, text_y + i * 3.5),
                },
            )

        # 9. Returnera bytes
        job_dir = settings.storage_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = job_dir / "drawing.dxf"
        doc.saveas(tmp_path)
        return tmp_path.read_bytes()
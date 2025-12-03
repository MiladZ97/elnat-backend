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

TRENCH_WIDTH = 2.5        # meter (eller samma enhet som dina 3857-koordinater)
TRENCH_BAR_SPACING = 4.0  # avstånd mellan tvärstreck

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
        request: CableRouteRequest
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

        # # 2) Kabel (blå linje, enkel)
        # gdf_cable = gpd.GeoSeries([cable_line_3857], crs="EPSG:3857")
        # gdf_cable.plot(ax=ax, linewidth=2, color="blue")

        # 3) Schakt – samma "stege"-mönster som i DXF
        if trench_line_3857 is not None:
            try:
                # Gör bredd & spacing proportionell mot kartans storlek
                bbox_size = max(maxx - minx, maxy - miny)
                preview_width = bbox_size / 300.0   # justera 150 upp/ner efter smak
                half_width = preview_width / 2.0

                bar_spacing = preview_width * 1.2   # avstånd mellan tvärstreck

                # a) två parallella kanter runt trench_line_3857
                left_edge = trench_line_3857.parallel_offset(
                    half_width, "left", join_style=2, mitre_limit=10.0
                )
                right_edge = trench_line_3857.parallel_offset(
                    half_width, "right", join_style=2, mitre_limit=10.0
                )

                # MultiLine → ta längsta delen
                if isinstance(left_edge, MultiLineString):
                    left_edge = max(left_edge.geoms, key=lambda g: g.length)
                if isinstance(right_edge, MultiLineString):
                    right_edge = max(right_edge.geoms, key=lambda g: g.length)

                # rita kanterna
                lineWidth = 0.3
                inst_type = getattr(request, "installation_type", None)
                useColorInt = self.installation_color(inst_type)
                useColorStr = self.map_Color(useColorInt)
                
                lx, ly = zip(*left_edge.coords)
                rx, ry = zip(*right_edge.coords)
                ax.plot(lx, ly, color=useColorStr, linewidth=lineWidth)
                ax.plot(rx, ry, color=useColorStr, linewidth=lineWidth)

                # b) tvärstreck över bandet
                length = trench_line_3857.length
                s = 0.0
                while s <= length:
                    p_center = trench_line_3857.interpolate(s)
                    s2 = min(s + 0.01, length)
                    p_next = trench_line_3857.interpolate(s2)

                    dx = p_next.x - p_center.x
                    dy = p_next.y - p_center.y
                    seg_len = (dx**2 + dy**2) ** 0.5 or 1.0

                    nx = -dy / seg_len
                    ny = dx / seg_len

                    x1 = p_center.x + nx * half_width
                    y1 = p_center.y + ny * half_width
                    x2 = p_center.x - nx * half_width
                    y2 = p_center.y - ny * half_width

                    ax.plot([x1, x2], [y1, y2], color=useColorStr, linewidth=lineWidth)
                    s += bar_spacing

            except Exception as e:
                print(
                    f"[WARN] Failed to draw trench pattern in debug preview, "
                    f"falling back to single line: {e}"
                )
                gdf_trench = gpd.GeoSeries([trench_line_3857], crs="EPSG:3857")
                gdf_trench.plot(ax=ax, linewidth=2, color="red")

        ax.set_axis_off()

        out_dir = settings.storage_dir / job_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "debug_preview.png"

        fig.savefig(out_file, bbox_inches="tight", pad_inches=0, dpi=200)
        plt.close(fig)

        print(f"[DEBUG] Saved debug preview: {out_file}")
        
    def installation_color(self, installation_type: str | None) -> int:
        """
        Map CableRouteRequest.installation_type -> DXF ACI color.
        1=red, 2=yellow, 3=green, 4=cyan, 5=blue, 6=magenta, 7=white, ...
        """
        mapping = {
            "Markkabel": 3,          # green
            "Kanalisation": 5,       # blue
            "Schakt med kabel": 2,   # yellow
            "Endast schakt": 1,      # red
        }
        return mapping.get(installation_type, 7)  # default: white
    
    def map_Color(self, color_int: int | None) -> str:
        """
        Mappar en DXF ACI-färg (1–255) till en Matplotlib-färgsträng.
        Används i PNG-debug (save_debug_preview_3857).
        """
        aci_to_mpl = {
            1: "red",
            2: "yellow",
            3: "green",
            4: "cyan",
            5: "blue",
            6: "magenta",
            7: "white",
            8: "gray",
            9: "lightgray",
        }
        if color_int is None:
            return "black"
        return aci_to_mpl.get(int(color_int), "black")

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
        inst_type = getattr(request, "installation_type", None)
        
        doc.layers.new("CABLE_CENTERLINE", dxfattribs={"color": self.installation_color(inst_type)}) # Vit
        doc.layers.new("TRENCH_WITH_DUCT", dxfattribs={"color": self.installation_color(inst_type)}) # Turkos
        doc.layers.new("TRENCH_NO_DUCT", dxfattribs={"color": self.installation_color(inst_type)})   # Röd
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
        
        try:
            half_width = TRENCH_WIDTH / 2.0

            # 2 parallella linjer runt trench_line_3857
            left_edge = trench_line_3857.parallel_offset(
                half_width, "left", join_style=2, mitre_limit=10.0
            )
            right_edge = trench_line_3857.parallel_offset(
                half_width, "right", join_style=2, mitre_limit=10.0
            )

            # Ibland får man MultiLineString från parallel_offset – ta längsta delen
            if isinstance(left_edge, MultiLineString):
                left_edge = max(left_edge.geoms, key=lambda g: g.length)
            if isinstance(right_edge, MultiLineString):
                right_edge = max(right_edge.geoms, key=lambda g: g.length)

            # Rita kanterna
            left_coords = [(float(x), float(y)) for x, y in left_edge.coords]
            right_coords = [(float(x), float(y)) for x, y in right_edge.coords]

            msp.add_lwpolyline(
                left_coords,
                dxfattribs={"layer": "TRENCH_NO_DUCT"},  # samma lager/färg som din schakt
            )
            msp.add_lwpolyline(
                right_coords,
                dxfattribs={"layer": "TRENCH_NO_DUCT"},
            )

            # Tvärstreck över bandet
            length = trench_line_3857.length
            s = 0.0
            bars = []
            while s <= length:
                # punkt på mittenlinjen
                p_center = trench_line_3857.interpolate(s)

                # liten offset framåt för att få riktning
                s2 = min(s + 0.01, length)
                p_next = trench_line_3857.interpolate(s2)

                dx = p_next.x - p_center.x
                dy = p_next.y - p_center.y
                seg_len = (dx**2 + dy**2) ** 0.5 or 1.0

                # normalvektor (vinkelrätt mot linjen)
                nx = -dy / seg_len
                ny = dx / seg_len

                # två ändpunkter på tvärstrecket
                x1 = p_center.x + nx * half_width
                y1 = p_center.y + ny * half_width
                x2 = p_center.x - nx * half_width
                y2 = p_center.y - ny * half_width

                bars.append(((x1, y1), (x2, y2)))
                s += TRENCH_BAR_SPACING

            # rita alla tvärstreck
            for (x1, y1), (x2, y2) in bars:
                msp.add_lwpolyline(
                    [(float(x1), float(y1)), (float(x2), float(y2))],
                    dxfattribs={"layer": "TRENCH_NO_DUCT"},
                )

        except Exception as e:
            print(f"[WARN] Failed to draw trench pattern, falling back to single line: {e}")

        # 🔍 DEBUG: spara en PNG där vi ser kabel + schakt på kartan
        try:
            self.save_debug_preview_3857(
                job_id=job_id,
                cable_line_3857=center_line,
                trench_line_3857=trench_line_3857,
                bbox_3857=bbox,
                request=request
            )
        except Exception as e:
            print(f"[WARN] Could not create debug preview: {e}")

        # 6. Rita kabelcenterlinje
        # msp.add_lwpolyline(
        #     full_route_coords_3857,
        #     dxfattribs={
        #         "layer": "CABLE_CENTERLINE",
        #         "color": centerline_color,
        #     },
        # )

        # 7. Rita schaktlinje
        # trench_layer = "TRENCH_WITH_DUCT" if config.with_ducts else "TRENCH_NO_DUCT"
        # msp.add_lwpolyline(
        #     trench_coords_3857,
        #     dxfattribs={"layer": trench_layer},
        # )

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
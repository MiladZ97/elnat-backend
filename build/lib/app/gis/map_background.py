from __future__ import annotations
import matplotlib
matplotlib.use("Agg")


from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

import geopandas as gpd
from shapely.geometry import LineString, box
import contextily as cx
import matplotlib.pyplot as plt

from .coords import XY
from ..config import settings


@dataclass
class MapBackgroundConfig:
    buffer_m: float = 400.0
    zoom: int = 17
    figsize: tuple[float, float] = (8, 8)
    dpi: int = 800

class MapBackgroundGenerator:
    def __init__(self, config: MapBackgroundConfig | None = None) -> None:
        self.config = config or MapBackgroundConfig()

    def generate_for_line_wgs84(
        self,
        job_id: str,
        start_lat: float,
        start_lon: float,
        end_lat: float,
        end_lon: float,
    ) -> Tuple[str, Tuple[float, float, float, float]]:
        from shapely.geometry import LineString
        import matplotlib.pyplot as plt
        import contextily as cx
        from pathlib import Path
        import geopandas as gpd
        from ..config import settings

        line_wgs = LineString([(start_lon, start_lat), (end_lon, end_lat)])

        gdf_wgs = gpd.GeoSeries([line_wgs], crs="EPSG:4326")
        gdf_3857 = gdf_wgs.to_crs(epsg=3857)

        # buffer runt linjen i meter
        buf = gdf_3857.buffer(self.config.buffer_m)
        minx, miny, maxx, maxy = buf.total_bounds

        fig, ax = plt.subplots(figsize=self.config.figsize)
        ax.set_xlim(minx, maxx)
        ax.set_ylim(miny, maxy)

        cx.add_basemap(
            ax,
            crs="EPSG:3857",
            zoom=self.config.zoom,
        )
        ax.set_axis_off()

        rel_path = f"{job_id}/background.png"
        out_dir: Path = settings.storage_dir / job_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "background.png"

        fig.savefig(
            out_file,
            bbox_inches="tight",
            pad_inches=0,
            dpi=self.config.dpi,
        )
        plt.close(fig)

        # bbox i samma CRS som DXF (3857)
        return rel_path, (minx, miny, maxx, maxy)


from __future__ import annotations
from typing import List, Tuple
import osmnx as ox
import geopandas as gpd
from shapely.geometry import LineString
from ..config import settings

def route_along_roads_wgs84(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
) -> List[Tuple[float, float]]:
    """
    Försöker beräkna en väg-baserad rutt mellan start/slut (WGS84, lat/lon)
    och returnerar en lista (x, y) i EPSG:3857 (meter) för DXF.
    Kastar RuntimeError om något går fel – generate() hanterar fallback.
    """

    try:
        center_lat = (start_lat + end_lat) / 2.0
        center_lon = (start_lon + end_lon) / 2.0

        # Stor radie för att vara generös
        dist_m = 10000

        print(f"[DEBUG] Routing center lat/lon: {center_lat}, {center_lon}")
        print(f"[DEBUG] Routing dist_m: {dist_m}")

        G = ox.graph_from_point(
            (center_lat, center_lon),
            dist=dist_m,
            network_type="drive",  # ev. 'all' om du vill ha gångvägar också
        )

        print(
            f"[DEBUG] Graph nodes: {G.number_of_nodes()}, edges: {G.number_of_edges()}"
        )

        if G.number_of_edges() == 0:
            raise RuntimeError("Graph contains no edges – no roads found in area.")

        # Närmaste noder
        orig_node = ox.nearest_nodes(G, start_lon, start_lat)
        dest_node = ox.nearest_nodes(G, end_lon, end_lat)

        # Kortaste väg
        route = ox.shortest_path(G, orig_node, dest_node, weight="length")

        # Geometri i WGS84
        route_gdf = ox.routing.route_to_gdf(G, route)
        line_wgs: LineString = route_gdf.iloc[0].geometry

        # Projicera till 3857
        gdf_line = gpd.GeoSeries([line_wgs], crs="EPSG:4326")
        line_3857 = gdf_line.to_crs(epsg=3857)[0]

        coords_3857 = [(float(x), float(y)) for x, y in line_3857.coords]
        if len(coords_3857) < 2:
            raise RuntimeError("Route has fewer than 2 points.")
        return coords_3857

    except Exception as e:
        raise RuntimeError(f"OSM road routing failed: {e}") from e

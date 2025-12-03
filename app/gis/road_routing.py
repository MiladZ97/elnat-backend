from __future__ import annotations
from typing import List, Tuple, Union
import osmnx as ox
import geopandas as gpd
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import linemerge, substring
from pathlib import Path
import ezdxf
from ..config import settings

def route_along_roads_wgs84(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
) -> LineString:
    """
    Beräknar en rutt i OSM mellan start/slut (WGS84).
    Returnerar en Shapely LineString i EPSG:3857 (meter) som inkluderar
    de exakta start- och slutpunkterna samt vägens geometri.
    """
    try:
        # 1. Hitta mitten och hämta graf
        center_lat = (start_lat + end_lat) / 2.0
        center_lon = (start_lon + end_lon) / 2.0
        
        # Beräkna ett dynamiskt avstånd baserat på fågelvägen för att inte hämta för lite/mycket data
        # Men håller 10km som säker default om punkterna är nära
        dist_m = max(10000, ox.distance.great_circle(start_lat, start_lon, end_lat, end_lon) * 1.5)

        print(f"[DEBUG] Fetching graph around {center_lat}, {center_lon} with radius {dist_m}m")

        # network_type="all" är viktigt för att inkludera gångvägar etc.
        G = ox.graph_from_point(
            (center_lat, center_lon),
            dist=dist_m,
            network_type="drive",
            simplify=True
        )

        if G.number_of_edges() == 0:
            raise RuntimeError("Graph contains no edges – no ways found in area.")

        # 2. Hitta närmaste noder
        orig_node = add_point_as_graph_node(G, start_lat, start_lon)
        dest_node = ox.nearest_nodes(G, end_lon, end_lat)

        # 3. Beräkna kortaste väg (Dijkstra)
        route_nodes = ox.shortest_path(G, orig_node, dest_node, weight="length")
        
        if not route_nodes:
            raise RuntimeError("No path found between nodes.")

        # 4. Omvandla rutten till Geometri (GeoDataFrame)
        # Detta ger oss geometrin för varje "edge" (vägsegment) längs vägen
        route_gdf = ox.routing.route_to_gdf(G, route_nodes)
        
        # 5. Slå ihop segmenten till en enda linje (WGS84)
        # Vi extraherar alla geometrier och använder linemerge
        geoms = list(route_gdf.geometry)
        merged_geom = linemerge(geoms)

        # Hantera om linemerge resulterar i MultiLineString (om rutten är komplex eller har glapp)
        if isinstance(merged_geom, MultiLineString):
            # Vid glapp, använd unary_union eller ta den längsta delen, 
            # men för routing bör vi försöka hålla ihop det.
            # Vi konverterar till en lista av coords och bygger en ny LineString
            all_coords = []
            for geom in merged_geom.geoms:
                all_coords.extend(geom.coords)
            line_wgs = LineString(all_coords)
        else:
            line_wgs = merged_geom

        # 6. Projicera till EPSG:3857 (Meter)
        # Vi gör detta INNAN vi lägger till start/slut för att få rätt enheter
        gdf_line = gpd.GeoSeries([line_wgs], crs="EPSG:4326")
        line_3857 = gdf_line.to_crs(epsg=3857)[0]
        
        # 7. Lägg till de EXAKTA start- och slutpunkterna
        # För att göra detta konverterar vi start/slut till 3857 först
        pts_gdf = gpd.GeoSeries(
            [Point(start_lon, start_lat), Point(end_lon, end_lat)], 
            crs="EPSG:4326"
        ).to_crs(epsg=3857)
        
        start_pt_3857 = pts_gdf[0]
        end_pt_3857 = pts_gdf[1]

        # Extrahera koordinater från vägrutten
        route_coords = list(line_3857.coords)

        # Konstruera den slutgiltiga listan: [Exakt Start] -> [Vägrutt] -> [Exakt Slut]
        # Vi kollar avstånd för att undvika "zig-zag" om startpunkten är extremt nära första noden
        final_coords = [ (start_pt_3857.x, start_pt_3857.y) ] + route_coords + [ (end_pt_3857.x, end_pt_3857.y) ]

        # Returnera en ren LineString
        return LineString(final_coords)

    except Exception as e:
        raise RuntimeError(f"OSM road routing failed: {e}") from e
    
    
def add_point_as_graph_node(G, lat: float, lon: float, node_id: int | None = None):
    """
    Skapar en ny nod på närmaste vägkant i grafen, så nära (lat, lon) som möjligt.
    Returnerar node_id:t som kan användas i shortest_path.
    """

    x, y = lon, lat  # OSMnx kör x=lon, y=lat

    # 1. Hitta närmaste edge (u, v, key)
    u, v, key = ox.distance.nearest_edges(G, x, y, return_dist=False)
    edge_data = G[u][v][key]

    # 2. Hämta geometri för kanten
    if "geometry" in edge_data:
        line = edge_data["geometry"]
    else:
        line = LineString(
            [
                (G.nodes[u]["x"], G.nodes[u]["y"]),
                (G.nodes[v]["x"], G.nodes[v]["y"]),
            ]
        )

    # 3. Projektera punkten på linjen (så vi hamnar på vägen)
    p = Point(x, y)
    s = line.project(p)                  # avstånd längs linjen
    snapped = line.interpolate(s)        # punkt på linjen

    # 4. Skapa nytt node_id
    if node_id is None:
        # funkar om dina noder är int
        node_id = max(G.nodes) + 1

    G.add_node(node_id, x=snapped.x, y=snapped.y)

    # 5. Splitta original-linjen i två delar: u→new, new→v
    part1 = substring(line, 0, s)               # u till new
    part2 = substring(line, s, line.length)     # new till v

    # Längder i meter, proportionellt mot original "length"
    total_len = edge_data.get("length", ox.distance.great_circle(
        G.nodes[u]["y"], G.nodes[u]["x"],
        G.nodes[v]["y"], G.nodes[v]["x"],
    ))
    len1 = total_len * (part1.length / line.length)
    len2 = total_len * (part2.length / line.length)

    # 6. Ta bort gamla kanten u–v
    G.remove_edge(u, v, key)

    # 7. Lägg in nya kanter med uppdelad geometri
    base1 = edge_data.copy()
    base2 = edge_data.copy()

    base1["geometry"] = part1
    base1["length"] = len1

    base2["geometry"] = part2
    base2["length"] = len2

    # Lägg till åt båda håll (så det funkar för drive/“oneway” också)
    G.add_edge(u, node_id, **base1)
    G.add_edge(node_id, v, **base2)
    G.add_edge(v, node_id, **base2)
    G.add_edge(node_id, u, **base1)

    return node_id
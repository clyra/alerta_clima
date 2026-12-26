import math
from dataclasses import dataclass

import shapely
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry

KM_POR_GRAU_LAT = 110.57
KM_POR_GRAU_LON_EQUADOR = 111.32


@dataclass
class Area:
    geometria: BaseGeometry

    @classmethod
    def de(cls, poligonos: list[list[tuple[float, float]]]) -> "Area":
        partes = [shapely.make_valid(Polygon(p)) for p in poligonos if len(p) >= 4]
        geometria = shapely.unary_union(partes) if partes else Polygon()
        shapely.prepare(geometria)
        return cls(geometria)

    def casa(self, lat: float, lon: float, raio_km: float = 0) -> bool:
        if self.geometria.is_empty:
            return False
        if self.geometria.covers(Point(lon, lat)):
            return True
        if raio_km <= 0:
            return False
        kx = math.cos(math.radians(lat)) * KM_POR_GRAU_LON_EQUADOR
        dlat = raio_km / KM_POR_GRAU_LAT
        dlon = raio_km / kx if kx > 0 else 360
        minx, miny, maxx, maxy = self.geometria.bounds
        if lon + dlon < minx or lon - dlon > maxx or lat + dlat < miny or lat - dlat > maxy:
            return False
        # projeção equirretangular local centrada no ponto, em km
        projetada = shapely.transform(
            self.geometria, lambda c: (c - [lon, lat]) * [kx, KM_POR_GRAU_LAT]
        )
        return projetada.distance(Point(0, 0)) <= raio_km

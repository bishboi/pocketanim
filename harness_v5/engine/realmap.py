"""Real maps for a free-form scene: countries, coasts, rivers and places from Natural Earth, and the world's states as
they stood in a year (historical-basemaps), drawn as ordinary Manim shapes a scene animates like any other. Built on
harness v3's geo.py (its data is fetched once into harness_v3/.cache/geo).

    from realmap import Map
    m = Map("india")                              # a region, a country, or "LON0,LAT0,LON1,LAT1"; fitted to 12 x 6.6
    m = Map("europe", year=1500)                  # the states of the map nearest 1500 (2000 BC .. 2010)
    self.play(FadeIn(m))
    self.play(m["France"].animate.set_fill(CORAL, 0.8))   # a country (or a state of the year) that is part of the map
    h = m.highlight("Bengal", color=CORAL)        # a country, state, province or sea, shaded on top (a new shape)
    p = m.pin("Calicut")                          # a dot and its name at the real place
    r = m.route(["Lisbon", "Cape Town", "Calicut"])   # a line through real places (Create it, or MoveAlongPath)
    m.at("Delhi")                                 # the place's point on the screen, where the map now stands

Every name is checked: an unknown one raises a ValueError naming the close matches. The map is a VGroup
[sea, land, borders, rivers, names]; marks made from it (highlight, pin, route, river, label) are new shapes placed
where the map stands when they are made: group them with the map (VGroup(m, h)) to move them together.
"""

from __future__ import annotations

import difflib
import math
import sys
from pathlib import Path

import numpy as np
from manim import (ORIGIN, RIGHT, UP, Circle, Dot, LineJointType, Rectangle, Text, VGroup, VMobject)

_V3 = Path(__file__).resolve().parent.parent.parent / "harness_v3" / "engine"
if str(_V3) not in sys.path:
    sys.path.append(str(_V3))
import geo as _geo  # noqa: E402

INK, PAPER = "#1D1C1A", "#EFE4C8"
FONT = "Inter"
LAND, SEA, BORDER = "#E3D3A6", "#8DB3C7", "#8A7F6A"
ACCENT, CORAL, TEAL = "#F7C514", "#D35836", "#2E7D74"

__all__ = ["Map", "REGIONS"]
REGIONS = sorted(_geo.REGIONS)


def _polys(g):
    from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
    if g is None or g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, (MultiPolygon, GeometryCollection)):
        return [q for part in g.geoms for q in _polys(part)]
    return []


class Map(VGroup):
    def __init__(self, region: str = "world", year: int | None = None, width: float = 12.0, height: float = 6.6,
                 land: str = LAND, sea: str = SEA, border: str = BORDER, rivers: bool = False, names: bool = False,
                 provinces: bool = False, frame: bool = True, **kwargs):
        super().__init__(**kwargs)
        from shapely.geometry import box
        from shapely.ops import unary_union
        try:
            lon0, lat0, lon1, lat1 = _geo.bounds(region)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"no map region {region!r}: use a country, one of {', '.join(REGIONS[:12])}..., or "
                             f"'LON0,LAT0,LON1,LAT1' ({e})") from None
        self.region, self.year = region, (int(year) if year is not None else None)
        self.k = math.cos(math.radians((lat0 + lat1) / 2))
        # the window widened round its middle to fill width x height
        sx, sy = (lon1 - lon0) * self.k, lat1 - lat0
        if sx / sy < width / height:
            grow = (sy * width / height / self.k - (lon1 - lon0)) / 2
            lon0, lon1 = max(-180.0, lon0 - grow), min(180.0, lon1 + grow)
        else:
            grow = (sx * height / width - sy) / 2
            lat0, lat1 = max(-85.0, lat0 - grow), min(85.0, lat1 + grow)
        self.bounds = (lon0, lat0, lon1, lat1)
        self.s = min(width / ((lon1 - lon0) * self.k), height / (lat1 - lat0))
        self.mid = ((lon0 + lon1) / 2, (lat0 + lat1) / 2)
        self.span = max(lon1 - lon0, lat1 - lat0)
        self.clip = box(*self.bounds)
        sw, sh = (lon1 - lon0) * self.k * self.s, (lat1 - lat0) * self.s
        # three hidden points carried along when the map moves or scales: where its own coordinates go
        self._ref = VGroup(*(Dot(p, radius=0.001).set_opacity(0) for p in (ORIGIN, RIGHT, UP)))
        self.sea = Rectangle(width=sw, height=sh, fill_color=sea, fill_opacity=0.45,
                             stroke_color=border if frame else sea, stroke_width=2 if frame else 0)
        self.land, self.borders, self.rivers, self.names_ = VGroup(), VGroup(), VGroup(), VGroup()
        self.parts: dict[str, VGroup] = {}
        self._shapes: dict[str, object] = {}
        today = _geo.countries(self.bounds)
        self._land_g = unary_union([g.buffer(0) for _, g in today]).intersection(self.clip.buffer(1.0))
        if self.year is None:
            for name, g in today:
                mob = self._shape(g, fill=land, stroke=border, width=1.2)
                if len(mob):
                    self.land.add(mob)
                    self.parts[name], self._shapes[name] = mob, g
        else:
            self.land.add(*self._shape(self._land_g, fill=land, stroke=land, width=0.8))
            states = _geo.states(self.year, self.bounds)
            try:
                free = self._land_g.difference(unary_union([g.buffer(0) for _, g in states]))
            except Exception:  # noqa: BLE001
                free = None
            for name, g in states:
                g = self._on_land(g, free)
                # each state: its area (no fill yet, so set_fill shades it) with its border
                mob = self._shape(g, fill=land, stroke=border, width=1.5, opacity=0.0)
                if len(mob):
                    self.borders.add(mob)
                    self.parts[name], self._shapes[name] = mob, g
        if provinces and self.year is None:
            seen = self.clip.intersection(self._land_g).area or 1.0
            big = {n for n, g in today if g.intersection(self.clip).area > 0.12 * seen}
            for _, _a, g in _geo.provinces(self.bounds, {_geo.admin_of(n) for n in big}):
                self.borders.add(*self._shape(g.intersection(self._land_g), fill=None, stroke=border, width=0.6))
        if rivers:
            for _, g in _geo.rivers(self.bounds):
                self.rivers.add(*self._line(g, SEA, 1.8))
        if names:
            self.names_ = self._names(sw / 2, sh / 2)
        self.add(self.sea, self.land, self.borders, self.rivers, self.names_, self._ref)

    # ---- names
    def names(self) -> list[str]:
        """The countries (or, with a year, the states) drawn on this map, biggest first."""
        def area(n):
            try:
                return self._shapes[n].intersection(self.clip).area
            except Exception:  # noqa: BLE001
                return 0
        return sorted(self.parts, key=area, reverse=True)

    def _close(self, name: str, pool) -> str:
        near = difflib.get_close_matches(str(name), list(pool), n=4, cutoff=0.5)
        return f" (did you mean {', '.join(repr(n) for n in near)}?)" if near else ""

    def __getitem__(self, name):
        if isinstance(name, (int, slice)):
            return super().__getitem__(name)
        if name in self.parts:
            return self.parts[name]
        low = {k.lower(): k for k in self.parts}
        if str(name).lower() in low:
            return self.parts[low[str(name).lower()]]
        what = f"in {self.year}" if self.year is not None else "today"
        raise ValueError(f"{name!r} is not a {'state' if self.year is not None else 'country'} on this map ({what})"
                         + self._close(name, self.parts) + f"; on it: {', '.join(self.names()[:15])}")

    # ---- where things are
    def _local(self, lon: float, lat: float) -> np.ndarray:
        return np.array([(lon - self.mid[0]) * self.k * self.s, (lat - self.mid[1]) * self.s, 0.0])

    def _screen(self, lon: float, lat: float) -> np.ndarray:
        o, x, y = (d.get_center() for d in self._ref)
        p = self._local(lon, lat)
        return o + p[0] * (x - o) + p[1] * (y - o)

    def lonlat(self, place) -> tuple[float, float]:
        if isinstance(place, (tuple, list)) and len(place) == 2:
            return float(place[0]), float(place[1])
        try:
            return _geo.place(str(place), self.bounds)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"no place {place!r} found ({e}): give another spelling or (lon, lat)") from None

    def at(self, place) -> np.ndarray:
        """The point of a place (a name, or (lon, lat)) on the screen, where the map now stands. A place beyond the
        map's window is put on its edge, on the way to where it is (a ship "from Lisbon" comes in from that side)."""
        lon, lat = self.lonlat(place)
        lon0, lat0, lon1, lat1 = self.bounds
        if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
            cx, cy = self.mid
            t = 1.0
            for p, c, lo, hi in ((lon, cx, lon0, lon1), (lat, cy, lat0, lat1)):
                if p > hi:
                    t = min(t, (hi - c) / (p - c))
                elif p < lo:
                    t = min(t, (lo - c) / (p - c))
            t *= 0.97
            lon, lat = cx + (lon - cx) * t, cy + (lat - cy) * t
        return self._screen(lon, lat)

    def inside(self, place) -> bool:
        """Whether a place is inside the map's window."""
        lon, lat = self.lonlat(place)
        lon0, lat0, lon1, lat1 = self.bounds
        return lon0 <= lon <= lon1 and lat0 <= lat <= lat1

    # ---- marks
    def highlight(self, name: str, color: str = CORAL, opacity: float = 0.7, year: int | None = None,
                  stroke_width: float = 2.5) -> VGroup:
        """A country, a state of the year (the map's, or `year`), a province or a sea, shaded where it is."""
        return self._mark(name, year, fill=color, stroke=color, width=stroke_width, opacity=opacity)

    def outline(self, name: str, color: str = CORAL, width: float = 5, year: int | None = None) -> VGroup:
        """A country's, state's, province's or sea's border only."""
        return self._mark(name, year, fill=None, stroke=color, width=width, opacity=0)

    def _mark(self, name, year, fill, stroke, width, opacity) -> VGroup:
        g = self._shapes.get(name)
        if g is None:
            y = year if year is not None else self.year
            try:
                g, _ = _geo.shape(str(name), int(y) if y is not None else None, self.bounds)
            except Exception:  # noqa: BLE001
                g = None
            if g is None or g.is_empty or not g.intersects(self.clip):
                alt = _geo.province(_geo._norm(str(name)), self.bounds)
                g = alt[0] if alt is not None else g
            if g is None or g.is_empty:
                raise ValueError(f"no country, state, province or sea {name!r} found" + self._close(name, self.parts))
            g = self._on_land(g, None) if y is not None else g
        out = self._shape(g, fill=fill, stroke=stroke, width=width, opacity=opacity, screen=True)
        if not len(out):
            raise ValueError(f"{name!r} is not inside this map's window ({self.region})")
        return out

    def pin(self, place, label: str | bool | None = None, color: str = CORAL, side=RIGHT, font_size: int = 26,
            radius: float = 0.11) -> VGroup:
        """A dot at a real place, and its name beside it (label=False: none). Part 0 is the dot."""
        p = self.at(place)
        dot = VGroup(Circle(radius=radius * 1.9, stroke_color=color, stroke_width=3),
                     Dot(radius=radius, color=color).set_stroke(PAPER, width=3, background=True)).move_to(p)
        g = VGroup(dot)
        if label is not False:
            words = str(place) if label in (None, True) else str(label)
            if isinstance(place, (tuple, list)) and label in (None, True):
                return g
            t = Text(words, font=FONT, font_size=font_size, color=INK, weight="BOLD")
            t.add_background_rectangle(color=PAPER, opacity=0.75, buff=0.06)
            g.add(t.next_to(dot, side, buff=0.12))
        return g

    def label(self, text: str, at, font_size: int = 28, color: str = INK) -> Text:
        """Words centred on a place (a name or (lon, lat)): a sea's or a region's name."""
        return Text(text, font=FONT, font_size=font_size, color=color).move_to(self.at(at))

    def route(self, places: list, color: str = CORAL, width: float = 5, smooth: bool = True, arc: float = 0.0) -> VMobject:
        """A line through real places in order (a voyage, a trade road, a march). `arc` bows each leg sideways."""
        pts = [self.at(p) for p in places]
        if len(pts) < 2:
            raise ValueError("a route needs two places or more")
        if arc:
            out = [pts[0]]
            for a, b in zip(pts, pts[1:]):
                d = b - a
                n = np.array([-d[1], d[0], 0.0])
                out += [a + d * 0.5 + n * arc * 0.5, b]
            pts = out
        m = VMobject(stroke_color=color, stroke_width=width)
        if smooth and len(pts) > 2:
            m.set_points_smoothly(pts)
        else:
            m.set_points_as_corners(pts)
        return m

    def river(self, name: str, color: str = SEA, width: float = 4) -> VGroup:
        try:
            g = _geo.river(str(name))
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"no river {name!r} ({e})") from None
        out = self._line(g, color, width, screen=True)
        if not len(out):
            raise ValueError(f"the river {name!r} is not inside this map's window")
        return out

    # ---- drawing
    def _on_land(self, g, free):
        try:
            g = g.buffer(0)
            seen = g.intersection(self.clip)
            grown = g.union(g.buffer(0.35).intersection(free)) if free is not None and not free.is_empty else g
            cut = grown.intersection(self._land_g)
        except Exception:  # noqa: BLE001
            return g
        return cut if seen.is_empty or cut.area >= 0.25 * seen.area else g

    def _shape(self, g, fill=None, stroke=None, width=1.2, opacity=1.0, screen=False) -> VGroup:
        try:
            g = g.intersection(self.clip)
        except Exception:  # noqa: BLE001
            g = g.buffer(0).intersection(self.clip)
        out = VGroup()
        to = self._screen if screen else self._local
        for p in _polys(g):
            if p.area < self.span ** 2 * 2e-5:
                continue
            p = p.simplify(self.span / 1500, preserve_topology=True)
            pts = [to(x, y) for x, y in list(p.exterior.coords)[:-1]]
            if len(pts) < 3:
                continue
            m = VMobject(fill_color=fill or INK, fill_opacity=opacity if fill else 0, stroke_color=stroke or fill or INK,
                         stroke_width=width)
            m.set_points_as_corners([*pts, pts[0]])
            m.joint_type = LineJointType.ROUND
            out.add(m)
        return out

    def _line(self, g, color, width, screen=False) -> VGroup:
        from shapely.geometry import LineString
        try:
            g = g.intersection(self.clip)
        except Exception:  # noqa: BLE001
            return VGroup()
        lines = [g] if isinstance(g, LineString) else list(getattr(g, "geoms", []))
        to = self._screen if screen else self._local
        out = VGroup()
        for ln in lines:
            if not isinstance(ln, LineString) or ln.length < self.span / 200:
                continue
            ln = ln.simplify(self.span / 1500)
            m = VMobject(stroke_color=color, stroke_width=width)
            m.set_points_as_corners([to(x, y) for x, y in ln.coords])
            m.joint_type = LineJointType.ROUND
            out.add(m)
        return out

    def _names(self, hw: float, hh: float) -> VGroup:
        out, boxes = VGroup(), []
        for n in self.names()[:16]:
            part = max(_polys(self._shapes[n].intersection(self.clip)), key=lambda p: p.area, default=None)
            if part is None or part.area / self.clip.area < 0.012:
                continue
            pt = part.representative_point()
            t = Text(n, font=FONT, font_size=20 + int(14 * min(1.0, part.area / self.clip.area * 5)), color=INK).set_opacity(0.6)
            t.move_to(self._local(pt.x, pt.y))
            bx = (t.get_left()[0] - 0.1, t.get_bottom()[1] - 0.06, t.get_right()[0] + 0.1, t.get_top()[1] + 0.06)
            if (bx[0] < -hw or bx[2] > hw or bx[1] < -hh or bx[3] > hh
                    or any(not (bx[2] < o[0] or o[2] < bx[0] or bx[3] < o[1] or o[3] < bx[1]) for o in boxes)):
                continue
            boxes.append(bx)
            out.add(t)
        return out


"""Field salinity-index map: a 10 m PNG from Sentinel-2 (Sentinel Hub Process API).

Colours show the spectral salinity index SI = sqrt(B02 * B04) in fixed bands. It is a
relative indicator of bright, salt-crusted bare soil, not a soil EC measurement.
Clouds/shadows, water and dense vegetation (where soil is not visible) get their own colours.
"""
import base64
import datetime as dt
import math

import httpx
from fastapi import APIRouter, Body, HTTPException

import sentinel
from security import BoundedCache

router = APIRouter()
PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"
POINT_HALF_M = 200          # point mode: 400 x 400 m around the point
MAX_SIDE_PX = 512
_cache = BoundedCache(max_items=96, ttl_seconds=12 * 3600)

# SI band edges and RGBA colours, also returned to the apps for the legend.
LEGEND = [
    {"key": "si1", "max": 0.15, "color": "#2e9e4f"},
    {"key": "si2", "max": 0.20, "color": "#f2d23a"},
    {"key": "si3", "max": 0.25, "color": "#f08c2a"},
    {"key": "si4", "max": 0.30, "color": "#d42a2a"},
    {"key": "si5", "max": None, "color": "#7a1020"},
    {"key": "veg", "color": "#1f6b3a"},
    {"key": "water", "color": "#3a7bd5"},
    {"key": "cloud", "color": "#b4bebe"},
]

EVALSCRIPT = """//VERSION=3
function setup() {
  return { input: [{ bands: ["B02", "B04", "B08", "SCL", "dataMask"] }],
           output: { bands: 4, sampleType: "UINT8" } };
}
function evaluatePixel(s) {
  if (s.dataMask === 0) return [0, 0, 0, 0];
  if ([3, 8, 9, 10, 11].indexOf(s.SCL) >= 0) return [180, 190, 190, 150];
  if (s.SCL === 6) return [58, 123, 213, 170];
  var ndvi = (s.B08 - s.B04) / (s.B08 + s.B04 + 1e-6);
  if (ndvi > 0.4) return [31, 107, 58, 170];
  var si = Math.sqrt(Math.max(0, s.B02 * s.B04));
  if (si < 0.15) return [46, 158, 79, 200];
  if (si < 0.20) return [242, 210, 58, 210];
  if (si < 0.25) return [240, 140, 42, 215];
  if (si < 0.30) return [212, 42, 42, 220];
  return [122, 16, 32, 225];
}"""


def _area(payload: dict):
    """Return (bounds for Sentinel Hub, [[south, west], [north, east]], cache key)."""
    polygon = payload.get("polygon")
    if polygon:
        bounds = sentinel.polygon_bounds(polygon)
        ring = bounds["geometry"]["coordinates"][0]
        lons = [p[0] for p in ring]
        lats = [p[1] for p in ring]
        key = ("poly",) + tuple((round(p[1], 5), round(p[0], 5)) for p in ring)
        return bounds, [[min(lats), min(lons)], [max(lats), max(lons)]], key
    try:
        lat, lon = float(payload["lat"]), float(payload["lon"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "lat/lon yoki polygon kerak")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(422, "Koordinata noto‘g‘ri")
    dlat = POINT_HALF_M / 111320
    dlon = POINT_HALF_M / (111320 * max(0.1, math.cos(math.radians(lat))))
    box = [lon - dlon, lat - dlat, lon + dlon, lat + dlat]
    bounds = {"bbox": box, "properties": {"crs": sentinel.WGS84}}
    return bounds, [[box[1], box[0]], [box[3], box[2]]], ("pt", round(lat, 4), round(lon, 4))


def _size(extent):
    (south, west), (north, east) = extent
    mid = math.radians((south + north) / 2)
    width_m = (east - west) * 111320 * math.cos(mid)
    height_m = (north - south) * 111320
    scale = max(1.0, max(width_m, height_m) / (10 * MAX_SIDE_PX))  # 10 m pixels, capped
    return max(8, round(width_m / 10 / scale)), max(8, round(height_m / 10 / scale)), round(10 * scale)


@router.post("/map")
async def salinity_map(payload: dict = Body(...)):
    try:
        days = int(payload.get("days", 90))
    except (TypeError, ValueError):
        raise HTTPException(422, "days son bo‘lishi kerak")
    if not 7 <= days <= 365:
        raise HTTPException(422, "days 7 dan 365 gacha bo‘lishi kerak")
    bounds, extent, key = _area(payload)
    cache_key = key + (days, dt.date.today().isoformat())
    cached = _cache.get(cache_key)
    if cached is not None:
        return cached

    width, height, pixel_m = _size(extent)
    end = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    start = end - dt.timedelta(days=days)
    body = {
        "input": {
            "bounds": bounds,
            "data": [{"type": "sentinel-2-l2a", "dataFilter": {
                "timeRange": {"from": sentinel._iso(start), "to": sentinel._iso(end)},
                "maxCloudCoverage": 60, "mosaickingOrder": "leastCC"}}],
        },
        "output": {"width": width, "height": height,
                   "responses": [{"identifier": "default", "format": {"type": "image/png"}}]},
        "evalscript": EVALSCRIPT,
    }
    access = await sentinel.token()
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(PROCESS_URL, json=body,
                                     headers={"Authorization": "Bearer " + access, "Accept": "image/png"})
    if response.status_code == 401:
        sentinel._token.update(value=None, expires=0)
    if response.status_code != 200 or not response.content.startswith(b"\x89PNG"):
        print("Sentinel Hub process error:", response.status_code, response.text[:300], flush=True)
        raise HTTPException(502, f"Sho‘rlanish xaritasi olinmadi (Sentinel Hub HTTP {response.status_code})")

    result = {
        "image": "data:image/png;base64," + base64.b64encode(response.content).decode("ascii"),
        "bounds": extent,
        "width": width, "height": height, "pixel_m": pixel_m,
        "period_days": days,
        "legend": LEGEND,
        "source": "Copernicus Sentinel-2 L2A, eng kam bulutli suratlar mozaikasi",
        "note": "SI — nisbiy sho‘rlanish indeksi. U tuproq EC qiymatini bevosita o‘lchamaydi; dala ichidagi tuz to‘plangan joylarni ko‘rsatadi.",
    }
    _cache.set(cache_key, result)
    return result

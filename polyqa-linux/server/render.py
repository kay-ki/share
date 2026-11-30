import base64
import io
import json
import os
from pathlib import Path

import numpy as np
import shapely
from osgeo import gdal
from PIL import Image, ImageDraw

from steps import FOLDER_STEM, bounds, read_geometry, read_metrics

PAPER = (237, 240, 236)
WATER = (22, 38, 45)
LAND = (212, 220, 216)
INK = (16, 36, 46)
TEAL = (31, 98, 115)
MAGENTA = (171, 31, 104)

SIDES = ("before", "after")
VIEWS = {
    "down": (("raster", "src"), ("raster", "down")),
    "grey": (("raster", "down"), ("raster", "grey")),
    "mask": (("raster", "grey"), ("mask", "mask")),
    "poly": (("mask", "mask"), ("outline", "poly")),
    "holes": (("outline", "poly"), ("closed", "holes")),
    "smooth": (("outline", "holes"), ("smoothed", "smooth")),
}
GEOMETRY_KINDS = {"outline", "closed", "smoothed"}
BURN = {"before": (INK, 2), "after": (TEAL, 3)}
VECTOR_LIMIT = 200_000
SIMPLIFY_PX = 0.5


def fit(width, height, px):
    scale = px / max(width, height)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def raster_extent(path):
    return bounds(gdal.Open(str(path)))


def paper(size):
    return Image.new("RGB", size, PAPER)


def read_window(path, extent, size, as_mask):
    ds = gdal.Open(str(path))
    gt = ds.GetGeoTransform()
    w, h = size
    x0, y0, x1, y1 = extent
    c0, c1 = (x0 - gt[0]) / gt[1], (x1 - gt[0]) / gt[1]
    r0, r1 = (y1 - gt[3]) / gt[5], (y0 - gt[3]) / gt[5]
    a0, a1 = max(c0, 0.0), min(c1, float(ds.RasterXSize))
    b0, b1 = max(r0, 0.0), min(r1, float(ds.RasterYSize))
    if a1 <= a0 or b1 <= b0:
        return paper(size)
    ox0, ox1 = round((a0 - c0) / (c1 - c0) * w), round((a1 - c0) / (c1 - c0) * w)
    oy0, oy1 = round((b0 - r0) / (r1 - r0) * h), round((b1 - r0) / (r1 - r0) * h)
    if ox1 <= ox0 or oy1 <= oy0:
        return paper(size)
    band = ds.GetRasterBand(1)
    table = band.GetColorTable()
    alg = gdal.GRIORA_NearestNeighbour if as_mask or table is not None else gdal.GRIORA_Average
    read = dict(xoff=a0, yoff=b0, win_xsize=a1 - a0, win_ysize=b1 - b0,
                buf_xsize=ox1 - ox0, buf_ysize=oy1 - oy0, resample_alg=alg)
    data = band.ReadAsArray(**read)
    nodata = band.GetNoDataValue()
    if as_mask:
        rgb = np.where((data != 0)[..., None], np.array(LAND), np.array(WATER))
    elif ds.RasterCount >= 3:
        rgb = np.stack([data] + [ds.GetRasterBand(i).ReadAsArray(**read) for i in (2, 3)], axis=2)
    elif table is not None:
        lut = np.zeros((256, 3), dtype="uint8")
        for i in range(min(table.GetCount(), 256)):
            lut[i] = table.GetColorEntry(i)[:3]
        rgb = lut[data]
    else:
        rgb = np.repeat(data[..., None], 3, axis=2)
    rgb = np.clip(rgb, 0, 255).astype("uint8")
    if nodata is not None and not as_mask:
        rgb[data == nodata] = PAPER
    canvas = np.empty((h, w, 3), dtype="uint8")
    canvas[:] = PAPER
    canvas[oy0:oy1, ox0:ox1] = rgb
    return Image.fromarray(canvas, "RGB")


def to_pixels(ring, extent, size):
    left, bottom, right, top = extent
    w, h = size
    xs, ys = np.asarray(ring.coords).T[:2]
    px = (xs - left) / (right - left) * w
    py = (top - ys) / (top - bottom) * h
    return list(zip(px.tolist(), py.tolist()))


def draw_outline(img, geom, extent, color, width):
    d = ImageDraw.Draw(img)
    for poly in geom.geoms:
        for ring in [poly.exterior, *poly.interiors]:
            d.line(to_pixels(ring, extent, img.size), fill=color, width=width, joint="curve")


def draw_filled(img, geom, extent, color, alpha):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for poly in shapely.get_parts(shapely.get_parts(geom)):
        if poly.is_empty or poly.geom_type != "Polygon":
            continue
        d.polygon(to_pixels(poly.exterior, extent, img.size), fill=color + (alpha,),
                  outline=color + (255,))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def draw_land(img, geom, extent):
    d = ImageDraw.Draw(img)
    for poly in geom.geoms:
        d.polygon(to_pixels(poly.exterior, extent, img.size), fill=LAND)
        for ring in poly.interiors:
            d.polygon(to_pixels(ring, extent, img.size), fill=WATER)


def shared_areas(geoms):
    tree = shapely.STRtree(geoms)
    return [geoms[i].intersection(geoms[j]) for i, j in zip(*tree.query(geoms, predicate="intersects")) if i < j]


def png(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def result(data, which):
    return (data.get(which) or {}).get("path")


def side_raster(data, kind, which, source_path):
    if kind == "mask":
        return result(data, "mask")
    if kind == "raster":
        return source_path if which == "src" else result(data, which)
    return result(data, "grey")


def line_layers(data, step, side):
    kind, which = VIEWS[step][SIDES.index(side)]
    layers = []
    first_kind, first_which = VIEWS[step][0]
    if side == "after" and first_kind in GEOMETRY_KINDS:
        layers.append(("ghost", result(data, first_which)))
    if kind in GEOMETRY_KINDS:
        layers.append((side, result(data, which)))
    return [(style, read_geometry(path)[0]) for style, path in layers]


def pick_lines(geoms, extent, size, window):
    tolerance = SIMPLIFY_PX * (extent[2] - extent[0]) / size[0]
    lines = [(style, shapely.simplify(g.boundary if window is None else shapely.clip_by_rect(g.boundary, *extent),
                                      tolerance, preserve_topology=False)) for style, g in geoms]
    if sum(shapely.get_num_coordinates(g) for _, g in lines) <= VECTOR_LIMIT:
        return lines, False
    return [], True


def encode_lines(style, geom, extent):
    parts = [np.asarray(p.coords)[:, :2] for p in shapely.get_parts(geom)
             if p.geom_type in ("LineString", "LinearRing") and len(p.coords) > 1]
    left, top = extent[0], extent[3]
    xy = np.concatenate(parts) if parts else np.zeros((0, 2))
    rel = np.column_stack([xy[:, 0] - left, top - xy[:, 1]]).astype("<f4")
    return {"style": style, "origin": [left, top], "sizes": [len(p) for p in parts],
            "xy": base64.b64encode(rel.tobytes()).decode("ascii")}


def render_side(data, step, side, raster, extent, size, window):
    kind, which = VIEWS[step][SIDES.index(side)]
    if not raster or (kind in GEOMETRY_KINDS and not result(data, which)):
        return {"png": None}
    img = read_window(raster, extent, size, as_mask=kind == "mask")
    if kind == "closed":
        closed = read_geometry(result(data, "holes"))[0].difference(read_geometry(result(data, "poly"))[0])
        if not closed.is_empty:
            img = draw_filled(img, closed, extent, MAGENTA, 130)
    geoms = line_layers(data, step, side)
    lines, burn = pick_lines(geoms, extent, size, window)
    if burn:
        for style, geom in geoms:
            if style in BURN:
                draw_outline(img, geom, extent, *BURN[style])
    out = {"png": png(img)}
    if lines:
        out["lines"] = [encode_lines(style, geom, extent) for style, geom in lines]
    return out


def guarded(make):
    try:
        return make()
    except Exception as exc:
        return {"png": None, "note": f"{type(exc).__name__}: {exc}"}


def merge_view(work, stems, stem, px, window):
    singles = {}
    for s in stems:
        path = result(read_metrics(work, s), "smooth")
        if path:
            singles[s] = read_geometry(path)[0]
    if not singles:
        return {"extent": None, "before": {"png": None}, "after": {"png": None}}
    if window is None:
        boxes = np.array([g.bounds for g in singles.values()])
        extent = [boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()]
        pad = max(extent[2] - extent[0], extent[3] - extent[1]) * 0.03
        extent = [extent[0] - pad, extent[1] - pad, extent[2] + pad, extent[3] + pad]
    else:
        extent = window
    extent = [float(v) for v in extent]
    size = fit(extent[2] - extent[0], extent[3] - extent[1], px)
    return {"extent": extent,
            "before": guarded(lambda: merge_before(singles, stem, extent, size)),
            "after": guarded(lambda: merge_after(work, singles, extent, size))}


def merge_before(singles, stem, extent, size):
    img = Image.new("RGB", size, WATER)
    for geom in singles.values():
        draw_land(img, geom, extent)
    for shared in shared_areas(list(singles.values())):
        img = draw_filled(img, shared, extent, MAGENTA, 130)
    for s, geom in singles.items():
        if s != stem:
            draw_outline(img, geom, extent, TEAL, 1)
    if stem in singles:
        draw_outline(img, singles[stem], extent, INK, 3)
    return {"png": png(img)}


def merge_after(work, singles, extent, size):
    path = result(read_metrics(work, FOLDER_STEM), "merge")
    if not path:
        return {"png": None}
    merged = read_geometry(path)[0]
    img = Image.new("RGB", size, WATER)
    draw_land(img, merged, extent)
    closed = merged.difference(shapely.union_all(list(singles.values())))
    if not closed.is_empty:
        img = draw_filled(img, closed, extent, MAGENTA, 130)
    draw_outline(img, merged, extent, INK, 2)
    return {"png": png(img)}


def build(work, stems, stem, step, px, source_path, window):
    if step == "merge":
        return merge_view(work, stems, stem, px, window)
    data = read_metrics(work, stem)
    rasters = {side: side_raster(data, *VIEWS[step][i], source_path) for i, side in enumerate(SIDES)}
    extents = [raster_extent(p) for p in rasters.values() if p]
    if not extents:
        return {"extent": None, "before": {"png": None}, "after": {"png": None}}
    if window is None:
        boxes = np.array(extents)
        extent = [boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()]
    else:
        extent = window
    extent = [float(v) for v in extent]
    size = fit(extent[2] - extent[0], extent[3] - extent[1], px)
    out = {"extent": extent}
    for side in SIDES:
        out[side] = guarded(lambda: render_side(data, step, side, rasters[side], extent, size, window))
    return out


def cache_file(work, stem, step, px):
    return work / "preview" / f"{stem}_{step}_{px}.json"


def stamp(work, stem, step):
    return (read_metrics(work, FOLDER_STEM if step == "merge" else stem).get(step) or {}).get("written")


def preview(work, stems, stem, step, px, source_path, window=None):
    current = stamp(work, stem, step)
    cached = cache_file(work, stem, step, px)
    if window is None and cached.exists():
        out = json.loads(cached.read_text())
        if out.get("stamp") == current:
            return out
    out = build(work, stems, stem, step, px, source_path, window)
    out["stamp"] = current
    if window is None and all(out[side].get("png") for side in SIDES):
        cached.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(cached) + ".part")
        tmp.write_text(json.dumps(out))
        os.replace(tmp, cached)
    return out


def clear(work, stem, step):
    folder = work / "preview"
    if not folder.exists():
        return
    for p in [*folder.glob(f"{stem}_{step}_[0-9]*.json"), *folder.glob(f"{stem}_{step}_*.png")]:
        p.unlink()

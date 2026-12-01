import json
import os
import re
from pathlib import Path

import numpy as np
import shapely
from osgeo import gdal, ogr, osr
from shapely.geometry import LinearRing, MultiPolygon, Polygon
from shapely.ops import unary_union
from shapely import wkb as shapely_wkb

gdal.UseExceptions()
ogr.UseExceptions()

STEPS = [
    ("down", "Downscale", "gdalwarp, nearest neighbour, am Zielgitter ausgerichtet, nur virtuell"),
    ("grey", "Graustufen", "Luminanz 0,2989 / 0,5870 / 0,1140 aus dem verkleinerten Raster"),
    ("mask", "Maske", "gültige Pixel gegen NoData, blockweise"),
    ("poly", "Polygonisieren", "GDALPolygonize, blockweise"),
    ("holes", "Löcher schließen", "Innenringe unter der Mindestfläche fallen weg"),
    ("smooth", "Glätten", "Douglas-Peucker im Abweichungsbudget, dann Chaikin"),
    ("merge", "Merge und GPKG", "Raster des Ordners vereinigt, Löcher erneut geschlossen, Attribute aus dem Ordnernamen"),
]
STEP_KEYS = [s[0] for s in STEPS]
SUBDIRS = {"down": "1_down", "grey": "2_grey", "mask": "3_mask",
           "poly": "4_poly", "holes": "5_holes", "smooth": "6_smooth"}
CREATE = ["TILED=YES", "BLOCKXSIZE=512", "BLOCKYSIZE=512", "COMPRESS=LZW", "BIGTIFF=IF_SAFER"]
FOLDER_STEM = "_ordner"
STRIPE = 256
DEV_QUANTILE = 99
SEARCH_PRECISION = 0.05
LOW_TOL = 1.0
WORST_MIN_VERTICES = 20
SPOT_COUNT = 10
SPOT_SPACING = 20
SPOT_CANDIDATES = 5000
TRIAL_MARGIN = 0.25


def de(x, digits=3):
    return f"{x:,.{digits}f}".replace(",", " ").replace(".", ",")


def count_label(n):
    return f"{de(n / 1e6, 1)} Mio." if n >= 1e6 else de(n, 0)


def metrics_file(work, stem):
    return work / "metrics" / f"{stem}.json"


def read_metrics(work, stem):
    p = metrics_file(work, stem)
    return json.loads(p.read_text()) if p.exists() else {}


def store_metrics(work, stem, data):
    p = metrics_file(work, stem)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, p)


def write_metrics(work, stem, key, payload):
    data = read_metrics(work, stem)
    data[key] = payload
    store_metrics(work, stem, data)


def step_output(work, step, stem):
    suffix = {"down": ".vrt", "grey": ".tif", "mask": ".tif"}.get(step, ".gpkg")
    out = work / SUBDIRS[step] / f"{stem}{suffix}"
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def result_path(work, stem, step):
    data = read_metrics(work, stem).get(step)
    if not data or not data.get("path"):
        raise RuntimeError("der Schritt davor liegt für dieses Raster nicht vor")
    return data["path"]


def stripes(width, height):
    for y in range(0, height, STRIPE):
        yield 0, y, width, min(STRIPE, height - y)


def spatial_ref(ds):
    if not ds.GetProjection():
        return None
    srs = osr.SpatialReference()
    srs.ImportFromWkt(ds.GetProjection())
    return srs


def crs_label(srs):
    if srs is None:
        return "keins"
    name, code = srs.GetAuthorityName(None), srs.GetAuthorityCode(None)
    return f"{name}:{code}" if name and code else (srs.GetName() or "ohne Code")


def pixel_size(ds):
    gt = ds.GetGeoTransform()
    return abs(gt[1]), abs(gt[5])


def bounds(ds):
    gt = ds.GetGeoTransform()
    left, top = gt[0], gt[3]
    right = left + gt[1] * ds.RasterXSize
    bottom = top + gt[5] * ds.RasterYSize
    return min(left, right), min(top, bottom), max(left, right), max(top, bottom)


def create_byte(path, like, nodata):
    driver = gdal.GetDriverByName("GTiff")
    out = driver.Create(str(path), like.RasterXSize, like.RasterYSize, 1, gdal.GDT_Byte, CREATE)
    out.SetGeoTransform(like.GetGeoTransform())
    out.SetProjection(like.GetProjection())
    if nodata is not None:
        out.GetRasterBand(1).SetNoDataValue(float(nodata))
    return out


def alpha_band(ds):
    for i in range(1, ds.RasterCount + 1):
        if ds.GetRasterBand(i).GetColorInterpretation() == gdal.GCI_AlphaBand:
            return i
    return None


def color_lut(band):
    table = band.GetColorTable()
    if table is None:
        return None
    lut = np.zeros((256, 3), dtype="float32")
    for i in range(min(table.GetCount(), 256)):
        lut[i] = table.GetColorEntry(i)[:3]
    return lut


def down(src_path, work, stem, target_res, crs_fallback):
    ds = gdal.Open(str(src_path))
    if ds.GetGeoTransform(can_return_null=True) is None:
        raise RuntimeError("keine Georeferenz – fehlt die World-Datei (.pgw, .wld, .tfw)?")
    srs = spatial_ref(ds)
    substitute = srs is None and bool(crs_fallback)
    if substitute:
        srs = osr.SpatialReference()
        srs.SetFromUserInput(str(crs_fallback))
    label = crs_label(srs)
    if srs is None or not srs.IsProjected():
        raise RuntimeError(f"CRS ist nicht projiziert ({label}) – unter „Parameter“ einen CRS-Ersatz eintragen")
    res = pixel_size(ds)[0]
    size_before = (ds.RasterXSize, ds.RasterYSize)
    unit_name = srs.GetLinearUnitsName()
    goal = target_res / srs.GetLinearUnits()
    coarse = res >= goal * 0.999
    out_path = str(step_output(work, "down", stem))
    wkt = srs.ExportToWkt()
    if coarse:
        gdal.Translate(out_path, ds, format="VRT", outputSRS=wkt)
    else:
        nodata = ds.GetRasterBand(1).GetNoDataValue()
        gdal.Warp(out_path, ds, format="VRT", xRes=goal, yRes=goal, resampleAlg="near",
                  targetAlignedPixels=True, srcSRS=wkt, dstSRS=wkt,
                  srcNodata=nodata, dstNodata=nodata, overviewLevel="NONE")
    ds = None
    done = gdal.Open(out_path)
    new_res = pixel_size(done)[0]
    size_after = (done.RasterXSize, done.RasterYSize)
    done = None
    gauges = [["Pixelgröße", f"{de(new_res, 3)} {unit_name}", "ok"],
              ["Kein Upscale", "nichts zu tun" if coarse else f"{de(res, 2)} → {de(new_res, 2)}", "ok"],
              ["CRS", f"{label}, Ersatz" if substitute else label, "ok"]]
    return {"path": out_path, "flag": False, "gauges": gauges,
            "before": f"{de(res, 2)} m, {size_before[0]} × {size_before[1]} px",
            "after": f"{de(new_res, 2)} m, {size_after[0]} × {size_after[1]} px"}


def color_count(ds):
    return 3 if ds.RasterCount >= 3 else 1


def pixel_values(path, x, y):
    ds = gdal.Open(path)
    col, row = (int(np.floor(v)) for v in gdal.ApplyGeoTransform(gdal.InvGeoTransform(ds.GetGeoTransform()), x, y))
    if not (0 <= col < ds.RasterXSize and 0 <= row < ds.RasterYSize):
        return None
    return [float(ds.GetRasterBand(i).ReadAsArray(col, row, 1, 1)[0, 0]) for i in range(1, color_count(ds) + 1)]


def value_label(values):
    return de(values[0], 0) if len(set(values)) == 1 else " · ".join(de(v, 0) for v in values)


def grey(work, stem, nodata_fallback, picked):
    ds = gdal.Open(result_path(work, stem, "down"))
    bands, alpha = ds.RasterCount, alpha_band(ds)
    first = ds.GetRasterBand(1)
    lut = color_lut(first) if bands <= 2 else None
    file_nodata = first.GetNoDataValue()
    nodata = file_nodata if file_nodata is not None else nodata_fallback
    colors = color_count(ds)
    if picked is not None:
        if len(picked) not in (1, colors):
            raise RuntimeError(f"NoData per Klick hat {len(picked)} Werte, dieser Raster {colors} Farbbänder")
        nodata = picked if len(picked) == colors else picked * colors
    else:
        nodata = None if nodata is None else [nodata] * colors
    if nodata is None and not alpha:
        out_nodata = None
    elif lut is not None or nodata is None or len(set(nodata)) > 1 or not 0 <= nodata[0] <= 255:
        out_nodata = 0
    else:
        out_nodata = int(nodata[0])
    out_path = str(step_output(work, "grey", stem))
    out = create_byte(out_path, ds, out_nodata)
    band = out.GetRasterBand(1)
    nudged = 0
    for x, y, w, h in stripes(ds.RasterXSize, ds.RasterYSize):
        raw = [ds.GetRasterBand(i).ReadAsArray(x, y, w, h) for i in range(1, colors + 1)]
        invalid = np.zeros((h, w), dtype=bool)
        if nodata is not None:
            invalid = np.all([r == v for r, v in zip(raw, nodata)], axis=0)
        if alpha:
            invalid |= ds.GetRasterBand(alpha).ReadAsArray(x, y, w, h) == 0
        if lut is not None:
            rgb = lut[raw[0]].transpose(2, 0, 1)
        elif colors == 3:
            rgb = np.stack(raw).astype("float32")
        else:
            rgb = None
        if rgb is None:
            g = np.clip(raw[0], 0, 255).astype("uint8")
        else:
            g = np.clip(np.rint(0.2989 * rgb[0] + 0.5870 * rgb[1] + 0.1140 * rgb[2]), 0, 255).astype("uint8")
        if out_nodata is not None:
            # a valid pixel whose grey value equals NoData would turn into a hole
            clash = ~invalid & (g == out_nodata)
            nudged += int(clash.sum())
            g[clash] = 1 if out_nodata == 0 else out_nodata - 1
            g[invalid] = out_nodata
        band.WriteArray(g, x, y)
    band.FlushCache()
    res = pixel_size(ds)[0]
    out, ds = None, None
    if picked is not None:
        source = value_label(nodata) + ", per Klick" + (" und Alphakanal" if alpha else "")
    elif alpha:
        source = "Alphakanal" + (f" und {value_label(nodata)}" if nodata is not None else "")
    elif nodata is None:
        source = "nicht gesetzt"
    else:
        source = value_label(nodata) + (", Ersatz" if file_nodata is None else "")
    gauges = [["Bänder", f"{bands} → 1" + (", Palette" if lut is not None else ""), "ok"],
              ["NoData aus", source, "flag" if out_nodata is None else "ok"],
              ["Grau = NoData, verschoben", count_label(nudged), "ok"]]
    return {"path": out_path, "flag": out_nodata is None, "gauges": gauges,
            "before": (f"{bands} Band, " if bands == 1 else f"{bands} Bänder, ") + f"{de(res, 2)} m",
            "after": f"1 Band, NoData {out_nodata if out_nodata is not None else 'keiner'}"}


def mask(work, stem, picked):
    ds = gdal.Open(result_path(work, stem, "grey"))
    out_path = str(step_output(work, "mask", stem))
    nodata = ds.GetRasterBand(1).GetNoDataValue()
    out = create_byte(out_path, ds, None)
    band_out, band_in = out.GetRasterBand(1), ds.GetRasterBand(1)
    hist = np.zeros(256, dtype="int64")
    valid = 0
    for x, y, w, h in stripes(ds.RasterXSize, ds.RasterYSize):
        block = band_in.ReadAsArray(x, y, w, h)
        if block.dtype == np.uint8:
            hist += np.bincount(block.ravel(), minlength=256)
        m = np.ones(block.shape, dtype="uint8") if nodata is None else (block != nodata).astype("uint8")
        valid += int(m.sum())
        band_out.WriteArray(m, x, y)
    band_out.FlushCache()
    total = ds.RasterXSize * ds.RasterYSize
    px = pixel_size(ds)
    area = px[0] * px[1]
    out, ds = None, None
    share = valid / total if total else 0.0
    plateaus = int(((hist / max(hist.sum(), 1)) > 0.05).sum()) if hist.sum() else 0
    bad_share = share <= 0.001 or share >= 0.999
    gauges = [["Gültige Pixel", f"{de(share * 100, 1)} %", "flag" if bad_share else "ok"],
              ["NoData-Wert", "nicht gesetzt" if nodata is None else de(nodata, 0) + (", per Klick" if picked else ""),
               "flag" if nodata is None else "ok"],
              ["Werte über 5 % Anteil", str(plateaus), "flag" if plateaus > 2 else "ok"]]
    return {"path": out_path, "flag": bad_share or nodata is None or plateaus > 2,
            "gauges": gauges, "valid_px": valid, "px_area": area,
            "before": "Graustufen",
            "after": f"Binärmaske, {count_label(valid)} gültige Pixel"}


def write_geometry(path, layer_name, srs, geom, props):
    if Path(path).exists():
        Path(path).unlink()
    source = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
    layer = source.CreateLayer(layer_name, srs, ogr.wkbMultiPolygon)
    for key in props:
        layer.CreateField(ogr.FieldDefn(key, ogr.OFTString))
    feature = ogr.Feature(layer.GetLayerDefn())
    for key, value in props.items():
        feature.SetField(key, value)
    feature.SetGeometry(ogr.CreateGeometryFromWkb(geom.wkb))
    layer.CreateFeature(feature)
    feature, layer, source = None, None, None


def read_geometry(path):
    source = ogr.Open(str(path))
    layer = source.GetLayer()
    srs = layer.GetSpatialRef().Clone()
    geoms = [shapely_wkb.loads(bytes(f.GetGeometryRef().ExportToWkb())) for f in layer]
    source = None
    parts = []
    for geom in geoms:
        parts.extend(geom.geoms if geom.geom_type == "MultiPolygon" else [geom])
    return MultiPolygon(parts), srs


def polygonize(work, stem, connectivity):
    src = result_path(work, stem, "mask")
    ds = gdal.Open(src)
    band = ds.GetRasterBand(1)
    srs = spatial_ref(ds)
    raw_path = step_output(work, "poly", stem).with_name(f"{stem}_roh.gpkg")
    if raw_path.exists():
        raw_path.unlink()
    raw = ogr.GetDriverByName("GPKG").CreateDataSource(str(raw_path))
    layer = raw.CreateLayer("roh", srs, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn("DN", ogr.OFTInteger))
    options = ["8CONNECTED=YES"] if int(connectivity) == 8 else []
    gdal.Polygonize(band, band, layer, 0, options)
    raw, layer = None, None

    source = ogr.Open(str(raw_path))
    parts = [shapely_wkb.loads(bytes(f.GetGeometryRef().ExportToWkb()))
             for f in source.GetLayer() if f.GetField("DN") == 1]
    source = None
    if not parts:
        raise RuntimeError("die Maske enthält kein einziges gültiges Pixel")
    geom = unary_union(parts) if len(parts) > 1 else parts[0]
    if geom.geom_type == "Polygon":
        geom = MultiPolygon([geom])
    out_path = str(step_output(work, "poly", stem))
    write_geometry(out_path, stem, srs, geom, {"raster": stem})

    left, bottom, right, top = bounds(ds)
    ds = None
    box = Polygon([(left, bottom), (right, bottom), (right, top), (left, top)])
    outside = geom.difference(box).area / geom.area * 100 if geom.area else 0.0
    md = read_metrics(work, stem)["mask"]
    ratio = geom.area / (md["valid_px"] * md["px_area"]) if md["valid_px"] else 0.0
    lat, lon = to_wgs84(srs, geom.centroid.x, geom.centroid.y)
    holes = sum(len(p.interiors) for p in geom.geoms)
    off = not 0.98 <= ratio <= 1.02
    gauges = [["Fläche ÷ Pixelfläche", de(ratio), "flag" if off else "ok"],
              ["Fläche außerhalb des Rasters", f"{de(outside, 1)} %", "flag" if outside > 0.1 else "ok"],
              ["Mitte in WGS 84", f"{de(lat, 4)} N  {de(lon, 4)} E", "ok"]]
    return {"path": out_path, "flag": off or outside > 0.1, "gauges": gauges,
            "before": "Binärmaske",
            "after": f"{len(geom.geoms)} Teil(e), {holes} Löcher"}


def to_wgs84(srs, x, y):
    target = osr.SpatialReference()
    target.ImportFromEPSG(4326)
    try:
        target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        source = srs.Clone()
        source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    except AttributeError:
        source = srs
    point = osr.CoordinateTransformation(source, target).TransformPoint(float(x), float(y))
    return point[1], point[0]


def drop_small_holes(geom, min_hole_area):
    kept, closed, smallest = [], 0, None
    for poly in geom.geoms:
        rings = []
        for ring in poly.interiors:
            area = Polygon(ring).area
            if area >= min_hole_area:
                rings.append(ring)
                smallest = area if smallest is None else min(smallest, area)
            else:
                closed += 1
        kept.append(Polygon(poly.exterior, rings))
    # islands inside a closed hole would end up nested in the filled shell
    return as_multi(unary_union(kept)), closed, smallest


def hole_count(geom):
    return sum(len(p.interiors) for p in geom.geoms)


def close_holes(work, stem, min_hole_area):
    geom, srs = read_geometry(result_path(work, stem, "poly"))
    new, closed, smallest = drop_small_holes(geom, min_hole_area)
    gain = (new.area / geom.area - 1) * 100 if geom.area else 0.0
    out_path = str(step_output(work, "holes", stem))
    write_geometry(out_path, stem, srs, new, {"raster": stem})
    remaining = sum(len(p.interiors) for p in new.geoms)
    before_holes = sum(len(p.interiors) for p in geom.geoms)
    gauges = [["Kleinstes Loch danach", "keine Löcher mehr" if smallest is None else f"{de(smallest, 0)} m²",
               "ok" if smallest is None or smallest >= min_hole_area else "flag"],
              ["Geschlossen", f"{closed} von {before_holes}", "ok"],
              ["Flächenzuwachs", f"+{de(gain, 2)} %", "flag" if gain > 5 else "ok"]]
    return {"path": out_path, "flag": gain > 5, "gauges": gauges,
            "before": f"{before_holes} Löcher",
            "after": f"{remaining} {'Loch' if remaining == 1 else 'Löcher'}, {closed} geschlossen"}


def dp(ring, tol):
    line = LinearRing(ring).simplify(tol, preserve_topology=False)
    return line if len(line.coords) >= 4 else LinearRing(ring)


def chaikin(ring, iterations):
    pts = np.asarray(ring.coords[:-1], dtype="float64")
    for _ in range(iterations):
        nxt = np.roll(pts, -1, axis=0)
        out = np.empty((len(pts) * 2, 2))
        out[0::2] = 0.75 * pts + 0.25 * nxt
        out[1::2] = 0.25 * pts + 0.75 * nxt
        pts = out
    return LinearRing(np.vstack([pts, pts[:1]]))


def segment_tree(ring):
    c = np.asarray(ring.coords)
    return shapely.STRtree(shapely.linestrings(np.stack([c[:-1], c[1:]], axis=1)))


def distances(points_of, tree):
    _, dist = tree.query_nearest(shapely.points(np.asarray(points_of.coords)), return_distance=True,
                                 all_matches=False)
    return dist


def deviation(original, cand, original_tree=None):
    tree = original_tree if original_tree is not None else segment_tree(original)
    return np.concatenate([distances(original, segment_tree(cand)), distances(cand, tree)])


def within_budget(dist, max_deviation, peak):
    return np.percentile(dist, DEV_QUANTILE) <= max_deviation and dist.max() <= peak


def repaired(ring):
    if ring.is_valid:
        return ring
    parts = [p for p in shapely.get_parts(shapely.get_parts(shapely.make_valid(Polygon(ring))))
             if p.geom_type == "Polygon" and not p.is_empty]
    return max(parts, key=lambda p: p.area).exterior if parts else None


def candidate(ring, tree, tol, its, max_deviation, peak, segment):
    # Chaikin cuts corners by a quarter of the edge length, so long straight edges blow the budget
    cand = chaikin(LinearRing(shapely.segmentize(dp(ring, tol), segment)), its)
    # one narrow channel makes the whole ring self-intersect; cut the loop off instead of rejecting the ring
    cand = repaired(cand)
    if cand is not None and within_budget(deviation(ring, cand, tree), max_deviation, peak):
        return cand
    return None


def smooth_ring(ring, max_deviation, peak, segment, iterations, floor):
    tree = segment_tree(ring)
    low = min(floor, max_deviation)
    for its in range(iterations, 0, -1):
        cand = candidate(ring, tree, max_deviation, its, max_deviation, peak, segment)
        if cand is not None:
            return cand, max_deviation
        lo, hi, best = low, max_deviation, None
        while hi - lo > SEARCH_PRECISION:
            mid = (lo + hi) / 2
            cand = candidate(ring, tree, mid, its, max_deviation, peak, segment)
            if cand is not None:
                best, lo = (cand, mid), mid
            else:
                hi = mid
        if best is None:
            cand = candidate(ring, tree, low, its, max_deviation, peak, segment)
            best = (cand, low) if cand is not None else None
        if best is not None:
            return best
    return ring, None


def rings(poly):
    return [poly.exterior, *poly.interiors]


def right_angles(ring):
    p, hits = right_angle_mask(ring)
    return int(hits.sum()), len(p)


def right_angle_mask(ring):
    p = np.asarray(ring.coords[:-1])[:, :2]
    if len(p) < 3:
        return p, np.zeros(len(p), dtype=bool)
    a = np.roll(p, 1, axis=0) - p
    b = np.roll(p, -1, axis=0) - p
    na, nb = np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1)
    ok = (na > 0) & (nb > 0)
    cos = np.zeros(len(p))
    cos[ok] = (a[ok, 0] * b[ok, 0] + a[ok, 1] * b[ok, 1]) / (na[ok] * nb[ok])
    ang = np.degrees(np.arccos(np.clip(cos, -1, 1)))
    return p, np.abs(ang - 90) < 5


def right_angle_share(geom):
    counts = [right_angles(r) for poly in geom.geoms for r in rings(poly)]
    total = sum(n for _, n in counts)
    return sum(h for h, _ in counts) / total * 100 if total else 0.0


def worst_ring(geom):
    worst = None
    for i, poly in enumerate(geom.geoms):
        for j, ring in enumerate(rings(poly)):
            hits, total = right_angles(ring)
            if total >= WORST_MIN_VERTICES and (worst is None or hits / total > worst[0]):
                worst = (hits / total * 100, f"Teil {i + 1} außen" if j == 0 else f"Teil {i + 1} Loch {j}", ring)
    return worst


def corner_spot(ring):
    p, hits = right_angle_mask(ring)
    pick = p[hits] if hits.any() else p
    x, y = pick[len(pick) // 2]
    return {"x": float(x), "y": float(y)}


def deviation_points(original, cand):
    points = np.concatenate([np.asarray(original.coords)[:, :2], np.asarray(cand.coords)[:, :2]])
    return points, deviation(original, cand)


def far_spots(points, dist, spacing):
    picked = []
    for i in np.argsort(dist)[::-1][:SPOT_CANDIDATES]:
        if len(picked) == SPOT_COUNT or dist[i] <= 0:
            break
        if all(np.hypot(*(points[i] - points[j])) >= spacing for j in picked):
            picked.append(i)
    return [{"x": float(points[i][0]), "y": float(points[i][1]), "dev": float(dist[i])} for i in picked]


def smooth_hint(stairs, quantile, top, valid, max_deviation, peak):
    if not valid:
        return "Geometrie ungültig: Abweichung senken"
    if stairs:
        return "Treppen bleiben: Abweichung erhöhen"
    if quantile > max_deviation:
        return "Linie zu weit weg: Abweichung senken"
    if top > peak:
        return "Einzelne Ausreißer: Stellen ansehen, passt es, Ausreißer-Grenze erhöhen"
    return ""


def vertex_count(geom):
    return sum(len(p.exterior.coords) + sum(len(r.coords) for r in p.interiors) for p in geom.geoms)


def smooth(work, stem, max_deviation, iterations, peak, segment):
    geom, srs = read_geometry(result_path(work, stem, "holes"))
    floor = (read_metrics(work, stem).get("mask") or {}).get("px_area", 0.0) ** 0.5
    result, tols = [], []
    for poly in geom.geoms:
        ext, tol = smooth_ring(poly.exterior, max_deviation, peak, segment, iterations, floor)
        if tol is None or not Polygon(ext, poly.interiors).is_valid:
            ext, tol = poly.exterior, None
        shell = Polygon(ext)
        kept, ring_tols = [], [tol]
        for ring in poly.interiors:
            cand, tol = smooth_ring(ring, max_deviation, peak, segment, iterations, floor)
            hole = Polygon(cand)
            clash = any(hole.intersects(Polygon(r)) for r in kept)
            if tol is None or not cand.is_valid or not shell.contains(hole) or clash:
                cand, tol = ring, None
            kept.append(cand)
            ring_tols.append(tol)
        result.append(Polygon(ext, kept))
        tols.append(ring_tols)
    new = MultiPolygon(result)
    if not new.is_valid:
        # neighbouring parts may overlap after smoothing; merging them keeps every ring in its budget
        new = as_multi(unary_union(result))
    out_path = str(step_output(work, "smooth", stem))
    write_geometry(out_path, stem, srs, new, {"raster": stem})
    pairs = [deviation_points(a, b) for old, cur, ring_tols in zip(geom.geoms, result, tols)
             for a, b, tol in zip(rings(old), rings(cur), ring_tols) if tol is not None]
    points = np.concatenate([p for p, _ in pairs]) if pairs else np.zeros((1, 2))
    dist = np.concatenate([d for _, d in pairs]) if pairs else np.zeros(1)
    quantile, top = float(np.percentile(dist, DEV_QUANTILE)), float(dist.max())
    flat = [tol for ring_tols in tols for tol in ring_tols]
    reverted = flat.count(None)
    low = sum(tol is None or tol < LOW_TOL for tol in flat)
    before_ang, after_ang = right_angle_share(geom), right_angle_share(new)
    stairs = after_ang > 20
    off = quantile > max_deviation or top > peak
    worst = worst_ring(new)
    gauges = [[f"Abweichung {DEV_QUANTILE} % / Spitze",
               f"{de(quantile, 2)} / {de(top, 2)} von {de(max_deviation, 2)} / {de(peak, 2)} m",
               "flag" if off else "ok"],
              ["Ecken mit 90 Grad", f"{de(before_ang, 1)} → {de(after_ang, 1)} %",
               "flag" if stairs else "ok"],
              [f"Ringe mit Douglas-Wert unter {de(LOW_TOL, 0)} m", f"{low} von {len(flat)}", "ok"],
              ["Geometrie gültig", f"ja, {reverted} Ring(e) ungeglättet" if new.is_valid else "nein",
               "ok" if new.is_valid else "flag"]]
    after = f"geglättet, {vertex_count(new)} Ecken"
    if worst:
        after += f", am eckigsten {worst[1]} mit {de(worst[0], 0)} % 90-Grad-Ecken"
    return {"path": out_path, "flag": off or not new.is_valid or stairs, "gauges": gauges,
            "before": f"Treppenkanten, {vertex_count(geom)} Ecken", "after": after,
            "spots": far_spots(points, dist, SPOT_SPACING * max_deviation),
            "corner": corner_spot(worst[2]) if worst else None,
            "hint": smooth_hint(stairs, quantile, top, new.is_valid, max_deviation, peak)}


def smooth_trial(work, stem, window, max_deviation, iterations, peak, segment):
    geom, _ = read_geometry(result_path(work, stem, "holes"))
    floor = (read_metrics(work, stem).get("mask") or {}).get("px_area", 0.0) ** 0.5
    x0, y0, x1, y1 = window
    # smoothing near the cut edges is distorted; the margin keeps that outside the window
    margin = max(x1 - x0, y1 - y0) * TRIAL_MARGIN + SPOT_SPACING * max_deviation
    cut = as_multi(shapely.clip_by_rect(geom, x0 - margin, y0 - margin, x1 + margin, y1 + margin))
    lines, points, dists = [], [], []
    for poly in cut.geoms:
        for ring in rings(poly):
            cand, tol = smooth_ring(ring, max_deviation, peak, segment, iterations, floor)
            lines.append(shapely.LineString(cand.coords))
            if tol is not None:
                p, d = deviation_points(ring, cand)
                points.append(p)
                dists.append(d)
    clipped = shapely.clip_by_rect(shapely.MultiLineString(lines), *window) if lines else shapely.MultiLineString()
    if not dists:
        return clipped, None, None
    p, d = np.concatenate(points), np.concatenate(dists)
    inside = d[(p[:, 0] >= x0) & (p[:, 0] <= x1) & (p[:, 1] >= y0) & (p[:, 1] <= y1)]
    if not len(inside):
        return clipped, None, None
    return clipped, float(np.percentile(inside, DEV_QUANTILE)), float(inside.max())


def folder_attributes(folder_name, pattern):
    attrs = {"ordner": folder_name}
    match = re.match(pattern, folder_name) if pattern else None
    if match:
        attrs.update({k: (v or "") for k, v in match.groupdict().items()})
    return attrs, bool(match)


def as_multi(geom):
    return MultiPolygon([p for p in shapely.get_parts(geom) if p.geom_type == "Polygon"])


def overlaps(geoms):
    tree = shapely.STRtree(geoms)
    pairs, area = 0, 0.0
    for i, j in zip(*tree.query(geoms, predicate="intersects")):
        if i < j:
            shared = geoms[i].intersection(geoms[j]).area
            pairs += shared > 0
            area += shared
    return pairs, area


def add_layer(source, name, srs, fields, rows):
    layer = source.CreateLayer(name, srs, ogr.wkbMultiPolygon)
    for key in fields:
        layer.CreateField(ogr.FieldDefn(key, ogr.OFTString))
    for geom, props in rows:
        feature = ogr.Feature(layer.GetLayerDefn())
        for key, value in props.items():
            feature.SetField(key, value)
        feature.SetGeometry(ogr.CreateGeometryFromWkb(geom.wkb))
        layer.CreateFeature(feature)
        feature = None


def merge(work, out_dir, folder_name, stems, pattern, min_hole_area):
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    out_path = str(Path(out_dir) / f"{folder_name}.gpkg")
    attrs, matched = folder_attributes(folder_name, pattern)
    rows, labels, srs = [], set(), None
    for stem in stems:
        done = read_metrics(work, stem).get("smooth") or {}
        if not done.get("path"):
            continue
        geom, stem_srs = read_geometry(done["path"])
        labels.add(crs_label(stem_srs))
        srs = srs or stem_srs
        rows.append((geom, {"raster": stem, **attrs}))
    if not rows:
        raise RuntimeError("kein einziges geglättetes Polygon im Ordner")
    singles = [g for g, _ in rows]
    union = as_multi(unary_union(singles))
    merged, closed, _ = drop_small_holes(union, min_hole_area)
    pairs, shared = overlaps(singles)
    if Path(out_path).exists():
        Path(out_path).unlink()
    source = ogr.GetDriverByName("GPKG").CreateDataSource(out_path)
    add_layer(source, folder_name, srs, list(attrs), [(merged, attrs)])
    add_layer(source, f"{folder_name}_einzeln", srs, ["raster", *attrs], rows)
    source = None
    written = len(rows)
    gauges = [["Raster im Ordner", f"{written} von {len(stems)}", "ok" if written == len(stems) else "flag"],
              ["CRS im Ordner", sorted(labels)[0] if len(labels) == 1 else f"{len(labels)} verschiedene",
               "ok" if len(labels) == 1 else "flag"],
              ["Attribute aus dem Ordnernamen",
               ", ".join(f"{k}={v}" for k, v in attrs.items() if k != "ordner") if matched else "Muster passt nicht",
               "ok" if matched else "flag"],
              ["Überlappung", f"{pairs} Paar(e), {de(shared, 0)} m²", "ok"],
              ["Löcher nach dem Vereinigen", f"{closed} geschlossen, {hole_count(merged)} bleiben", "ok"]]
    return {"path": out_path, "flag": written != len(stems) or len(labels) != 1 or not matched,
            "gauges": gauges,
            "before": f"{written} Einzelpolygone, {sum(len(g.geoms) for g in singles)} Teile",
            "after": f"vereinigt: {len(merged.geoms)} Teil(e), {hole_count(merged)} Löcher; "
                     f"einzeln im Layer {folder_name}_einzeln"}

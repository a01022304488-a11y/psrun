"""Conservative placement from supplied pixel regions; no photo recognition or edits."""
import argparse
import json
import math
from pathlib import Path


def number(value, label, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: expected a number")
    if not math.isfinite(value) or value < minimum:
        raise ValueError(f"{label}: invalid range")
    return float(value)


def rectangle(value, canvas, label):
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError(f"{label}: expected [left, top, right, bottom]")
    r = [number(v, label) for v in value]
    if not (r[0] < r[2] <= canvas[0] and r[1] < r[3] <= canvas[1]):
        raise ValueError(f"{label}: empty rectangle or outside canvas")
    return r


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def on_segment(p, a, b):
    return (abs(cross(a, b, p)) < 1e-8 and
            min(a[0], b[0]) - 1e-8 <= p[0] <= max(a[0], b[0]) + 1e-8 and
            min(a[1], b[1]) - 1e-8 <= p[1] <= max(a[1], b[1]) + 1e-8)


def segments_intersect(a, b, c, d):
    ac, ad, ca, cb = cross(a, b, c), cross(a, b, d), cross(c, d, a), cross(c, d, b)
    if ((ac > 0 > ad or ad > 0 > ac) and (ca > 0 > cb or cb > 0 > ca)):
        return True
    return any((on_segment(c, a, b), on_segment(d, a, b),
                on_segment(a, c, d), on_segment(b, c, d)))


def point_in_polygon(p, poly):
    inside = False
    for a, b in zip(poly, poly[1:] + poly[:1]):
        if on_segment(p, a, b):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]):
            hit = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if p[0] < hit:
                inside = not inside
    return inside


def rect_polygon(r):
    return [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]


def intersects(box, poly, gap=0):
    r = [box[0] - gap, box[1] - gap, box[2] + gap, box[3] + gap]
    # Bounding-box rejection before the exact polygon checks.
    if (max(p[0] for p in poly) < r[0] or min(p[0] for p in poly) > r[2] or
            max(p[1] for p in poly) < r[1] or min(p[1] for p in poly) > r[3]):
        return False
    corners = rect_polygon(r)
    if any(r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3] for p in poly):
        return True
    if any(point_in_polygon(p, poly) for p in corners):
        return True
    return any(segments_intersect(a, b, c, d)
               for a, b in zip(corners, corners[1:] + corners[:1])
               for c, d in zip(poly, poly[1:] + poly[:1]))


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def grid(lo, hi, preferred, step):
    if hi < lo:
        return []
    vals = [lo, hi, min(hi, max(lo, preferred))]
    vals += [lo + i * step for i in range(int((hi - lo) / step) + 1)]
    return sorted(set(round(v, 6) for v in vals))


def solve(data):
    raw_canvas = data.get("canvas", [])
    if not isinstance(raw_canvas, list) or len(raw_canvas) != 2:
        raise ValueError("canvas: expected [width, height]")
    W, H = [number(v, "canvas", 1) for v in raw_canvas]
    D = min(W, H)
    canvas = [W, H]
    margin = number(data.get("margin_px", 0.015 * D), "margin_px")
    clearance = number(data.get("clearance_px", 0.01 * D), "clearance_px")
    step = number(data.get("step_px", max(1, 0.005 * D)), "step_px", 0.5)
    aux_limit = number(data.get("max_aux_overlap", 0.08), "max_aux_overlap")
    if aux_limit > 1 or margin * 2 >= D:
        raise ValueError("invalid margin or overlap ratio")
    bundle = data["bundle"]
    aspect = number(bundle["aspect"], "aspect", 0.001)
    low = number(bundle.get("min_width", 0.18 * D), "min_width", 1)
    high = number(bundle.get("max_width", 0.30 * D), "max_width", 1)
    pref = number(bundle.get("preferred_width", 0.26 * D), "preferred_width", 1)
    if not low <= pref <= high:
        raise ValueError("require min_width <= preferred_width <= max_width")
    regions = data.get("protected")
    if not isinstance(regions, list) or not regions:
        raise ValueError("protected: supply the actual garment/shoe/text regions first")
    protected = []
    for i, region in enumerate(regions):
        label = region.get("id", f"protected-{i}")
        if "rect" in region:
            poly = rect_polygon(rectangle(region["rect"], canvas, label))
        else:
            raw = region.get("polygon", [])
            if not isinstance(raw, list) or len(raw) < 3:
                raise ValueError(f"{label}: expected a polygon with 3+ vertices")
            poly = []
            for p in raw:
                if not isinstance(p, list) or len(p) != 2:
                    raise ValueError(f"{label}: invalid point")
                x, y = [number(v, label) for v in p]
                if x > W or y > H:
                    raise ValueError(f"{label}: point outside canvas")
                poly.append((x, y))
            area2 = sum(a[0]*b[1] - b[0]*a[1] for a, b in zip(poly, poly[1:]+poly[:1]))
            if abs(area2) < 1e-6:
                raise ValueError(f"{label}: degenerate polygon")
        protected.append((label, poly, clearance))
    auxiliary = []
    for i, region in enumerate(data.get("auxiliary", [])):
        label = region.get("id", f"auxiliary-{i}")
        r = rectangle(region["rect"], canvas, label)
        core = rectangle(region.get("core_rect", r), canvas, label + " core")
        if not (r[0] <= core[0] < core[2] <= r[2] and r[1] <= core[1] < core[3] <= r[3]):
            raise ValueError(f"{label}: core must be within auxiliary rectangle")
        auxiliary.append((label, r))
        protected.append((label + " core", rect_polygon(core), 0))
    widths = grid(low, pref, pref, max(step, 0.02 * D))
    zones = data.get("zones", [])
    if not isinstance(zones, list) or not zones:
        raise ValueError("zones: supply visually identified empty-space zones first")
    candidates, budget = [], 0
    for i, zone in enumerate(zones):
        label = zone.get("id", f"zone-{i}")
        z = rectangle(zone["rect"], canvas, label)
        anchor = zone.get("anchor", [(z[0]+z[2])/2, z[3]])
        if not isinstance(anchor, list) or len(anchor) != 2:
            raise ValueError(f"{label}: invalid anchor")
        ax, ay = [number(v, label + " anchor") for v in anchor]
        if ax > W or ay > H:
            raise ValueError(f"{label}: anchor outside canvas")
        priority = number(zone.get("priority", i), label + " priority")
        for w in widths:
            h = w / aspect
            xs = grid(max(z[0], margin), min(z[2], W-margin)-w, ax-w/2, step)
            ys = grid(max(z[1], margin), min(z[3], H-margin)-h, ay-h, step)
            budget += len(xs) * len(ys)
            if budget > 1000000:
                raise ValueError("search too large; tighten zones or increase step_px")
            for x in xs:
                for y in ys:
                    box = [x, y, x+w, y+h]
                    if any(intersects(box, p, gap) for _, p, gap in protected):
                        continue
                    overlaps = []
                    valid = True
                    for name, r in auxiliary:
                        a = overlap(box, r)
                        ratio = a / ((r[2]-r[0]) * (r[3]-r[1]))
                        if ratio > aux_limit + 1e-8 or a > 0.12*w*h + 1e-8:
                            valid = False
                            break
                        if a:
                            overlaps.append({"id": name, "area_ratio": round(ratio, 6)})
                    if not valid:
                        continue
                    center = (x+w/2, y+h)
                    score = (0.30*priority + 2*abs(w-pref)/pref +
                             (abs(center[0]-ax)+abs(center[1]-ay))/D +
                             sum(o["area_ratio"] for o in overlaps))
                    candidates.append({"zone": label, "score": round(score, 6),
                        "bundle_box_px": [round(v, 4) for v in box],
                        "bundle_box_normalized": [round(v/d, 6) for v, d in zip(box, [W,H,W,H])],
                        "anchor_px": [round(v, 4) for v in center],
                        "width_px": round(w, 4), "height_px": round(h, 4),
                        "auxiliary_edge_overlap": overlaps})
    ranked = []
    for item in sorted(candidates, key=lambda c: (c["score"], c["zone"], c["bundle_box_px"])):
        if any(item["zone"] == c["zone"] and abs(item["width_px"]-c["width_px"]) < 0.03*D and
               sum(abs(a-b) for a,b in zip(item["anchor_px"], c["anchor_px"])) < 0.04*D for c in ranked):
            continue
        ranked.append(item)
        if len(ranked) == 5:
            break
    return {"status": "candidates_found" if ranked else "needs_reflow", "canvas": canvas,
            "recommended": ranked[0] if ranked else None, "candidates": ranked,
            "clearance_px": clearance, "margin_px": margin,
            "checks": "conservative visible-bundle rectangle against supplied protected polygons",
            "requires_visual_review": True,
            "note": "No photo recognition, text-legibility verification, reflow, or Photoshop edits performed."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        result = solve(json.loads(args.layout.read_text(encoding="utf-8-sig")))
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()

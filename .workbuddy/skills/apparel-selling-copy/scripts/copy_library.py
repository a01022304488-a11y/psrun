"""Read-only, standard-library selection and mechanical checks for apparel copy."""

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def norm(text):
    return re.sub(r"[\s_-]+", "", unicodedata.normalize("NFKC", text).casefold())


def number(value):
    if isinstance(value, bool):
        raise ValueError("比例必须是0–100的百分数，不能是布尔值")
    try:
        result = Decimal(str(value).strip().removesuffix("%").removesuffix("％"))
    except InvalidOperation as exc:
        raise ValueError("比例必须是0–100的百分数") from exc
    if not result.is_finite() or result < 0 or result > 100:
        raise ValueError("比例必须是0–100之间的有限数值")
    return result


def context(product, rules):
    if not isinstance(product, dict):
        raise ValueError("商品资料必须是JSON对象")
    raw = product.get("composition", {})
    if not isinstance(raw, dict):
        raise ValueError("composition必须是纤维名称到百分数的对象")
    aliases = {norm(k): v for k, v in rules["composition_aliases"].items()}
    composition = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("纤维名称必须是非空字符串")
        canonical = aliases.get(norm(key), key.strip())
        if canonical in composition:
            raise ValueError("同一纤维出现多个名称，请先合并确认: " + canonical)
        composition[canonical] = number(value)
    total = sum(composition.values(), Decimal(0))
    if total > 100:
        raise ValueError("成分合计超过100%，请核对资料")
    construction = product.get("construction", "未知")
    if not isinstance(construction, str):
        raise ValueError("construction必须是针织、梭织或未知")
    construction = rules["construction_aliases"].get(norm(construction), construction.strip())
    if construction not in {"针织", "梭织", "未知"}:
        raise ValueError("construction必须是针织、梭织或未知")
    raw_features = product.get("features", [])
    if not isinstance(raw_features, list) or any(not isinstance(x, str) or not x.strip() for x in raw_features):
        raise ValueError("features必须是已确认特征的非空字符串数组")
    reserved = {"100%棉", "高棉", "高莱赛尔", "针织", "梭织"}
    declared = {x.strip() for x in raw_features}
    ignored = sorted(declared & reserved)
    features = declared - reserved
    material_groups = {
        "含棉": ["棉"], "含莱赛尔": ["莱赛尔"], "含羊毛": ["羊毛"],
        "含锦纶": ["锦纶"], "含涤纶": ["涤纶"], "含麻": ["麻", "亚麻", "苎麻", "大麻"],
    }
    for feature, fibers in material_groups.items():
        present = any(composition.get(fiber, 0) > 0 for fiber in fibers)
        known_absent = not present and (total == 100 or all(fiber in composition for fiber in fibers))
        if feature in declared and known_absent:
            raise ValueError("成分与features矛盾，请确认后再生成: " + feature)
        if present:
            features.add(feature)
    positive_fibers = len([v for v in composition.values() if v > 0])
    if "混纺" in declared and total == 100 and positive_fibers < 2:
        raise ValueError("成分与features矛盾: 完整配方只有一种纤维，却声明混纺")
    if positive_fibers >= 2:
        features.add("混纺")
    pure = composition.get("棉") == Decimal(str(rules["pure_cotton_percent"]))
    if pure:
        features.add("100%棉")
    threshold = Decimal(str(rules["high_content_threshold_percent"]))
    # Missing cotton can be bounded by the unreported remainder; do not guess it is zero.
    high_cotton = composition["棉"] > threshold if "棉" in composition else (False if 100 - total <= threshold else None)
    if high_cotton:
        features.add("高棉")
    high_lyocell = composition.get("莱赛尔", 0) > threshold
    if high_lyocell:
        features.add("高莱赛尔")
    if construction != "未知":
        features.add(construction)
    return {
        "features": features,
        "construction": construction,
        "high_cotton": high_cotton,
        "high_lyocell": high_lyocell,
        "pure_cotton": pure,
        "cotton_known": "棉" in composition or total == 100,
        "composition_complete": total == 100,
        "composition_total": str(total),
        "ignored_reserved_features": ignored,
    }


def gate(concept, ctx, rules):
    restriction = concept["restriction"]
    if restriction == "pure_cotton":
        if ctx["pure_cotton"]:
            return None
        if ctx["cotton_known"]:
            return ("blocked", "棉含量不是100%，不能写纯棉或同义表达")
        return ("needs_input", "需确认棉含量是否为100%")
    if restriction == "high_cotton":
        if ctx["construction"] == "针织" and rules["knit_overrides_high_cotton"]:
            return None
        if ctx["high_cotton"] is True:
            if ctx["construction"] == "未知":
                return ("needs_input", "已知高棉，需确认织法以判断针织例外")
            return ("blocked", "棉含量超过50%的非针织面料禁用垂顺、垂感、抗皱及同义表达")
        if ctx["high_cotton"] is None:
            return ("needs_input", "需确认棉比例或针织属性，排除高棉禁词条件")
        return None
    if restriction == "knit":
        if ctx["construction"] == "针织":
            return ("blocked", "针织面料禁用耐磨及同义表达")
        if ctx["construction"] == "未知":
            return ("needs_input", "耐磨文案需先确认是否为针织")
        return None
    raise ValueError("不支持的规则: " + restriction)


def assess(text, ctx, rules, entries):
    reasons = []
    required = set()
    concepts = []
    normalized = norm(text)
    for concept in rules["concepts"]:
        if any(norm(term) in normalized for term in concept["terms"]):
            concepts.append(concept["id"])
            required.add(concept["requires"])
            issue = gate(concept, ctx, rules)
            if issue:
                reasons.append({"status": issue[0], "reason": issue[1]})
    exact = [entry for entry in entries if norm(entry["text"]) == normalized]
    for entry in exact:
        required.update(entry["requires"])
    missing = sorted(required - ctx["features"])
    if missing:
        reasons.append({"status": "needs_evidence", "reason": "缺少已确认特点: " + "、".join(missing)})
    priority = ["blocked", "needs_input", "needs_evidence"]
    status = next((s for s in priority if any(r["status"] == s for r in reasons)), "eligible" if exact else "review_required")
    return {
        "text": text, "status": status, "matched_concepts": concepts,
        "library_ids": [e["id"] for e in exact], "required_features": sorted(required),
        "reasons": reasons, "semantic_review_required": True,
    }


def validate(library, rules):
    if library.get("schema_version") != 1 or rules.get("schema_version") != 1:
        raise ValueError("不支持的schema_version")
    entries = library["entries"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("词库entries不能为空")
    ids, texts = set(), set()
    for entry in entries:
        if not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ["id", "text", "category"]):
            raise ValueError("词条缺少有效id、text或category")
        if entry["id"] in ids or norm(entry["text"]) in texts:
            raise ValueError("重复词条: " + entry["id"])
        ids.add(entry["id"])
        texts.add(norm(entry["text"]))
        req = entry.get("requires")
        if not isinstance(req, list) or not req or any(not isinstance(x, str) or not x.strip() for x in req):
            raise ValueError("词条requires必须包含事实条件: " + entry["id"])
        for concept in rules["concepts"]:
            if any(norm(term) in norm(entry["text"]) for term in concept["terms"]) and concept["requires"] not in req:
                raise ValueError("受限词缺少对应事实条件: " + entry["id"] + "/" + concept["requires"])
    return {"status": "valid", "entries": len(entries), "categories": dict(Counter(e["category"] for e in entries)), "features": len({f for e in entries for f in e["requires"]})}


def public_context(ctx):
    return {k: sorted(v) if isinstance(v, set) else v for k, v in ctx.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description="服装主图短文案浏览、筛选与规则检查（只读）")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate")
    for name in ["catalog", "select"]:
        p = sub.add_parser(name)
        p.add_argument("--category")
        p.add_argument("--max-chars", type=int, default=16)
        p.add_argument("--limit", type=int, default=30)
        if name == "select":
            p.add_argument("--product", required=True)
            p.add_argument("--explain", action="store_true")
        else:
            p.add_argument("--features", action="store_true")
    p = sub.add_parser("check")
    p.add_argument("--product", required=True)
    p.add_argument("--text", action="append", required=True)
    args = parser.parse_args(argv)
    library = load_json(ROOT / "references" / "copy-library.json")
    rules = load_json(ROOT / "references" / "rules.json")
    report = validate(library, rules)
    entries = library["entries"]
    if args.command == "validate":
        return report, 0
    if args.command == "catalog" and args.features:
        return {"features": sorted({f for e in entries for f in e["requires"]}), "notice": "特征名称清单，不是当前商品的已证实特点"}, 0
    if args.command in {"catalog", "select"}:
        if args.limit <= 0 or args.max_chars <= 0:
            raise ValueError("limit和max-chars必须大于0")
        entries = [e for e in entries if (not args.category or e["category"] == args.category) and len(e["text"]) <= args.max_chars]
    if args.command == "catalog":
        return {"notice": "仅浏览文案库，尚未判断商品适用性", "total": len(entries), "entries": entries[:args.limit]}, 0
    ctx = context(load_json(args.product), rules)
    if args.command == "check":
        if any(not x.strip() for x in args.text):
            raise ValueError("检查文案不能为空")
        checks = [assess(text, ctx, rules, library["entries"]) for text in args.text]
        return {"context": public_context(ctx), "mechanical_only": True, "checks": checks}, 0 if all(x["status"] == "eligible" for x in checks) else 1
    eligible, excluded = [], []
    for entry in entries:
        result = assess(entry["text"], ctx, rules, library["entries"])
        if result["status"] == "eligible":
            eligible.append(entry)
        else:
            excluded.append({"id": entry["id"], **result})
    output = {"context": public_context(ctx), "eligible_total": len(eligible), "entries": eligible[:args.limit], "excluded_counts": dict(Counter(x["status"] for x in excluded)), "semantic_review_required": True}
    if args.explain:
        output["excluded"] = excluded
    return output, 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        output, code = main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        output, code = {"status": "error", "message": str(exc)}, 2
    print(json.dumps(output, ensure_ascii=False, indent=2))
    raise SystemExit(code)

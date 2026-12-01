"""scripts/export_lyzr_kb.py — Export SQLite menu + nutrition + allergens for Lyzr Studio Knowledge Base.

Generates clean RAG-friendly Markdown + structured JSON from SQLite `menu_items`
so Lyzr's Menu & Allergen RAG Sub-Agent stays 100% grounded on verified dishes & prices.

Usage:
  python scripts/export_lyzr_kb.py
  python scripts/export_lyzr_kb.py --restaurant-id 1 --out-dir data/lyzr_kb
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.db import db, init_db  # noqa: E402
from app.net import NetError, request as http_request  # noqa: E402


def export_kb(
    conn,
    *,
    restaurant_id: int | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Export menu items (and optional nutrition/allergen fields) into Markdown & JSON."""
    sql = (
        "SELECT m.*, r.name AS restaurant_name, r.slug AS restaurant_slug "
        "FROM menu_items m JOIN restaurants r ON r.id = m.restaurant_id "
        "WHERE COALESCE(m.deleted, 0) = 0 "
    )
    params: list[Any] = []
    if restaurant_id is not None:
        sql += "AND m.restaurant_id = ? "
        params.append(restaurant_id)
    sql += "ORDER BY m.restaurant_id, m.category, m.name"

    items = [dict(r) for r in conn.execute(sql, params).fetchall()]
    target_dir = out_dir or (ROOT / "data" / "lyzr_kb")
    target_dir.mkdir(parents=True, exist_ok=True)

    md_lines = [
        "# Bolo Dukaan Verified Menu & Nutrition Knowledge Base",
        "",
        "All INR prices, allergens, and macros come strictly from SQLite ground truth.",
        "",
    ]
    json_records: list[dict[str, Any]] = []

    for it in items:
        price_rs = int(it.get("price_paise") or 0) / 100.0
        raw_veg = it.get("is_veg")
        veg_label = "Non-Vegetarian" if raw_veg == 0 else ("Vegetarian" if raw_veg == 1 else "Vegetarian / Unspecified")
        avail_label = "Available" if it.get("available", 1) else "Out of Stock"
        allergens = str(it.get("allergens") or "None listed").strip() or "None listed"
        kcal = it.get("kcal")
        protein_g = it.get("protein_g")

        rec = {
            "id": it["id"],
            "restaurant_id": it["restaurant_id"],
            "restaurant_name": it.get("restaurant_name", ""),
            "name": it["name"],
            "name_local": it.get("name_local", ""),
            "category": it.get("category", "Menu"),
            "price_paise": int(it.get("price_paise") or 0),
            "price_inr": round(price_rs, 2),
            "dietary": veg_label,
            "available": bool(it.get("available", 1)),
            "allergens": allergens,
            "kcal": kcal,
            "protein_g": protein_g,
        }
        json_records.append(rec)

        local_part = f" ({it['name_local']})" if it.get("name_local") else ""
        macro_bits = []
        if kcal is not None:
            macro_bits.append(f"{kcal} kcal")
        if protein_g is not None:
            macro_bits.append(f"{protein_g}g protein")
        macro_str = ", ".join(macro_bits) if macro_bits else "Not measured"

        md_lines.extend([
            f"## {it['name']}{local_part}",
            f"- **Restaurant:** {it.get('restaurant_name', 'Bolo Dukaan')} (ID {it['restaurant_id']})",
            f"- **Category:** {it.get('category', 'Menu')} | **Diet:** {veg_label} | **Status:** {avail_label}",
            f"- **Verified Price:** INR {price_rs:.2f} ({int(it.get('price_paise') or 0)} paise)",
            f"- **Allergens:** {allergens}",
            f"- **Nutrition:** {macro_str}",
            "",
        ])

    md_path = target_dir / "menu_knowledge_base.md"
    json_path = target_dir / "menu_knowledge_base.json"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    json_path.write_text(json.dumps(json_records, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "ok": True,
        "count": len(json_records),
        "markdown_path": str(md_path),
        "json_path": str(json_path),
    }


def sync_kb_to_lyzr(md_path: Path, *, rag_id: str | None = None) -> dict[str, Any]:
    """Upload the exported Markdown KB directly to Lyzr Studio RAG (`/v3/train/text/`)."""
    target_rag = (rag_id or config.LYZR_RAG_ID).strip()
    if not (config.LYZR_API_KEY and target_rag):
        return {"ok": False, "error": "LYZR_API_KEY and LYZR_RAG_ID are required"}
    text = md_path.read_text(encoding="utf-8")
    url = f"{config.LYZR_RAG_URL}/train/text/?rag_id={target_rag}"
    try:
        status, data = http_request(
            "POST",
            url,
            {"data": [{"text": text, "source": md_path.name}]},
            {"x-api-key": config.LYZR_API_KEY},
            timeout=25.0,
        )
        return {"ok": status < 400, "status": status, "rag_id": target_rag, "response": data}
    except NetError as exc:
        return {"ok": False, "rag_id": target_rag, "error": str(exc)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Bolo Dukaan SQLite menu for Lyzr Knowledge Base.")
    parser.add_argument("--restaurant-id", type=int, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--sync-lyzr", action="store_true", help="Train exported Markdown KB into Lyzr RAG.")
    parser.add_argument("--rag-id", type=str, default=None, help="Override LYZR_RAG_ID when syncing.")
    args = parser.parse_args()

    init_db()
    with db() as conn:
        res = export_kb(conn, restaurant_id=args.restaurant_id, out_dir=args.out_dir)
    if args.sync_lyzr:
        res["lyzr_sync"] = sync_kb_to_lyzr(Path(res["markdown_path"]), rag_id=args.rag_id)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

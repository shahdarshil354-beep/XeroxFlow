"""Configurable INR pricing engine for photocopy & printing shops."""
from __future__ import annotations

from typing import Dict, List, Optional


DEFAULT_PRICING: Dict[str, float | int | bool | str] = {
    "bw_single_a4": 2.0,
    "bw_double_a4": 3.0,          # per physical sheet (2 sides)
    "color_single_a4": 10.0,
    "color_double_a4": 18.0,      # per physical sheet (2 sides)
    "bw_single_a3": 5.0,
    "bw_double_a3": 8.0,
    "color_single_a3": 20.0,
    "color_double_a3": 36.0,
    "letter_multiplier": 1.0,
    "legal_multiplier": 1.25,
    "spiral_binding_fee": 30.0,
    "staple_fee": 5.0,
    "bulk_discount_threshold_sheets": 100,
    "bulk_discount_percent": 10.0,
    "odd_duplex_single_rate": False,
    "gst_enabled": False,
    "gst_percent": 18.0,
    "currency": "INR",
    "currency_symbol": "₹",
}


def count_selected_pages(total_pages: int, page_range: Optional[str]) -> int:
    """Count unique pages covered by a normalized range like '1-5, 8'."""
    if total_pages <= 0:
        return 0
    if not page_range or page_range.strip().lower() in {"all", ""}:
        return total_pages
    pages = set()
    for part in page_range.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_str, b_str = part.split("-", 1)
            try:
                a = max(1, int(a_str.strip()))
                b = min(total_pages, int(b_str.strip()))
                if a <= b:
                    pages.update(range(a, b + 1))
            except ValueError:
                continue
        else:
            try:
                p = int(part)
                if 1 <= p <= total_pages:
                    pages.add(p)
            except ValueError:
                continue
    return len(pages) if pages else total_pages


def expand_page_range(total_pages: int, page_range: Optional[str], preserve_order: bool = False) -> List[int]:
    """Expand a page range string into 1-indexed page numbers.

    When preserve_order=True, intentional duplicates/custom ordering (e.g. '1, 1' or '2, 1')
    are retained instead of deduplicated & sorted.
    """
    if total_pages <= 0:
        return []
    if not page_range or page_range.strip().lower() in {"all", ""}:
        return list(range(1, total_pages + 1))
    ordered: List[int] = []
    pages = set()
    for part in page_range.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_str, b_str = part.split("-", 1)
            try:
                a = max(1, int(a_str.strip()))
                b = min(total_pages, int(b_str.strip()))
                if a <= b:
                    rng = range(a, b + 1)
                    if preserve_order:
                        ordered.extend(rng)
                    else:
                        pages.update(rng)
            except ValueError:
                continue
        else:
            try:
                p = int(part)
                if 1 <= p <= total_pages:
                    if preserve_order:
                        ordered.append(p)
                    else:
                        pages.add(p)
            except ValueError:
                continue
    if preserve_order:
        return ordered if ordered else list(range(1, total_pages + 1))
    return sorted(pages) if pages else list(range(1, total_pages + 1))


def calculate_job_estimate(
    total_pages: int,
    copies: int,
    color_mode: str,
    duplex_mode: str,
    paper_size: str,
    page_range: Optional[str],
    pricing: Dict[str, float | int | bool | str],
    binding: bool = False,
    staple: bool = False,
) -> dict:
    """Calculate sheets, impressions, subtotal, discount, GST, and final total in INR."""
    selected_pages = count_selected_pages(total_pages, page_range)
    copies = max(1, int(copies or 1))
    color = "color" if (color_mode or "").lower() in {"color", "colour"} else "bw"
    duplex = "double" if (duplex_mode or "").lower() in {"double", "duplex", "both"} else "single"
    size = (paper_size or "A4").upper()

    total_impressions = selected_pages * copies
    if duplex == "double":
        sheets_per_copy = (selected_pages + 1) // 2
    else:
        sheets_per_copy = selected_pages
    total_sheets = sheets_per_copy * copies

    # Rate lookup (per sheet)
    if size == "A3":
        key = f"{color}_{duplex}_a3"
        rate_per_sheet = float(pricing.get(key, DEFAULT_PRICING[key]))
    else:
        key = f"{color}_{duplex}_a4"
        base_rate = float(pricing.get(key, DEFAULT_PRICING[key]))
        if size == "LETTER":
            rate_per_sheet = base_rate * float(pricing.get("letter_multiplier", 1.0))
        elif size == "LEGAL":
            rate_per_sheet = base_rate * float(pricing.get("legal_multiplier", 1.25))
        else:
            rate_per_sheet = base_rate

    subtotal = total_sheets * rate_per_sheet
    # Optional odd-page duplex fairness rule (off by default to preserve existing per-sheet pricing)
    if duplex == "double" and selected_pages % 2 == 1 and bool(pricing.get("odd_duplex_single_rate", False)):
        if size == "A3":
            single_rate = float(pricing.get(f"{color}_single_a3", DEFAULT_PRICING[f"{color}_single_a3"]))
        else:
            base_single = float(pricing.get(f"{color}_single_a4", DEFAULT_PRICING[f"{color}_single_a4"]))
            if size == "LETTER":
                single_rate = base_single * float(pricing.get("letter_multiplier", 1.0))
            elif size == "LEGAL":
                single_rate = base_single * float(pricing.get("legal_multiplier", 1.25))
            else:
                single_rate = base_single
        full_double_sheets = selected_pages // 2
        subtotal = copies * ((full_double_sheets * rate_per_sheet) + single_rate)

    if binding:
        subtotal += copies * float(pricing.get("spiral_binding_fee", 30.0))
    if staple:
        subtotal += copies * float(pricing.get("staple_fee", 5.0))

    threshold = int(pricing.get("bulk_discount_threshold_sheets", 100))
    discount_pct = float(pricing.get("bulk_discount_percent", 0.0))
    discount = 0.0
    if threshold > 0 and discount_pct > 0 and total_sheets >= threshold:
        discount = round(subtotal * (discount_pct / 100.0), 2)

    taxable = max(0.0, subtotal - discount)
    gst_enabled = bool(pricing.get("gst_enabled", False))
    gst_pct = float(pricing.get("gst_percent", 18.0)) if gst_enabled else 0.0
    gst_amount = round(taxable * (gst_pct / 100.0), 2) if gst_enabled else 0.0
    total_amount = round(taxable + gst_amount, 2)

    return {
        "selected_pages": selected_pages,
        "copies": copies,
        "total_impressions": total_impressions,
        "sheets_per_copy": sheets_per_copy,
        "total_sheets": total_sheets,
        "rate_per_sheet": round(rate_per_sheet, 2),
        "subtotal": round(subtotal, 2),
        "discount": discount,
        "gst_amount": gst_amount,
        "total_amount": total_amount,
        "currency_symbol": str(pricing.get("currency_symbol", "₹")),
    }


def calculate_items_estimate(
    total_pages: int,
    items: List[dict],
    pricing: Dict[str, float | int | bool | str],
) -> dict:
    """Calculate per-variant subtotals and combined order total (bulk discount + GST)."""
    item_estimates: List[dict] = []
    combined_subtotal = 0.0
    combined_sheets = 0
    combined_impressions = 0
    combined_selected_pages = 0

    for item in items:
        est = calculate_job_estimate(
            total_pages=total_pages,
            copies=int(item.get("copies") or 1),
            color_mode=item.get("color_mode") or "bw",
            duplex_mode=item.get("duplex_mode") or "single",
            paper_size=item.get("paper_size") or "A4",
            page_range=item.get("page_range") or "all",
            pricing=pricing,
            binding=bool(item.get("binding", False)),
            staple=bool(item.get("staple", False)),
        )
        item_estimates.append(est)
        combined_subtotal += float(est["subtotal"])
        combined_sheets += int(est["total_sheets"])
        combined_impressions += int(est["total_impressions"])
        combined_selected_pages += int(est["selected_pages"])

    threshold = int(pricing.get("bulk_discount_threshold_sheets", 100))
    discount_pct = float(pricing.get("bulk_discount_percent", 0.0))
    discount = 0.0
    if threshold > 0 and discount_pct > 0 and combined_sheets >= threshold:
        discount = round(combined_subtotal * (discount_pct / 100.0), 2)

    taxable = max(0.0, combined_subtotal - discount)
    gst_enabled = bool(pricing.get("gst_enabled", False))
    gst_pct = float(pricing.get("gst_percent", 18.0)) if gst_enabled else 0.0
    gst_amount = round(taxable * (gst_pct / 100.0), 2) if gst_enabled else 0.0
    total_amount = round(taxable + gst_amount, 2)
    avg_rate = round(combined_subtotal / combined_sheets, 2) if combined_sheets > 0 else 0.0

    return {
        "items": item_estimates,
        "selected_pages": combined_selected_pages if len(items) == 1 else max((e["selected_pages"] for e in item_estimates), default=0),
        "sheets_per_copy": item_estimates[0]["sheets_per_copy"] if len(item_estimates) == 1 else combined_sheets,
        "total_sheets": combined_sheets,
        "total_impressions": combined_impressions,
        "rate_per_sheet": item_estimates[0]["rate_per_sheet"] if len(item_estimates) == 1 else avg_rate,
        "subtotal": round(combined_subtotal, 2),
        "discount": discount,
        "gst_amount": gst_amount,
        "total_amount": total_amount,
        "currency_symbol": str(pricing.get("currency_symbol", "₹")),
    }

"""Smart natural-language command & instruction parser for photocopy shops.

Supports English + common Indian photocopy shop phrasing (e.g. "both side",
"xerox", "b&w", "colour", "sets", "rangin", "dono side", "ek side", "aur",
"baaki") plus Devanagari keywords, and MULTI-VARIANT requests such as:
  - "1 copy B&W and 1 copy colour, single side, A4"
  - "Page 1 colour, rest B&W, 1 copy, single side"
  - "ek b&w aur ek rangin dono side"
  - "2 sets B&W double side + 1 copy A3 colour"
Strictly classifies control commands (START, CANCEL, STATUS, HELP).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional


_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
}

_COPY_WORD_PATTERN = (
    r"\d+|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"ek|do|teen|char|paanch|एक|दो|तीन|चार|पांच|पाँच"
)

_BW_REGEX = re.compile(
    r"\b(?:b\s*&\s*w|b/w|bw|black\s*(?:and|&|n)\s*white|black\s*white|grayscale|greyscale|normal\s+print|sada|white\s*black|monochrome)\b"
    r"|ब्लैक|सफेद|सादा",
    flags=re.IGNORECASE,
)
_COLOR_REGEX = re.compile(
    r"\b(?:colou?r(?:ed)?|clr|rangin|rangeen|rgb)\b|रंगीन|कलर",
    flags=re.IGNORECASE,
)
_DOUBLE_REGEX = re.compile(
    r"\b(?:double\s*-?\s*sid(?:e|ed)|duplex|both\s*-?\s*sid(?:e|ed)|two\s*-?\s*sid(?:e|ed)|2\s*-?\s*sid(?:e|ed)|front\s*(?:and|&|/)\s*back|back\s*to\s*back|dono\s*side|ultha\s*pulta|double)\b"
    r"|दोनों\s*साइड|आगे\s*पीछे",
    flags=re.IGNORECASE,
)
_SINGLE_REGEX = re.compile(
    r"\b(?:single\s*-?\s*sid(?:e|ed)|one\s*-?\s*sid(?:e|ed)|1\s*-?\s*sid(?:e|ed)|simplex|ek\s*side|front\s*only|single\s*page|single)\b"
    r"|एक\s*साइड|सिंगल",
    flags=re.IGNORECASE,
)
_REST_PAGES_REGEX = re.compile(
    r"\b(?:rest(?:\s+of(?:\s+the)?\s+pages?)?|remaining(?:\s+pages?)?|baaki(?:\s+pages?|\s+sab)?|other\s+pages?|all\s+other\s+pages?)\b|बाकी",
    flags=re.IGNORECASE,
)


@dataclass
class ParsedItem:
    """One print variant / line item extracted from a message clause."""
    copies: Optional[int] = None
    color_mode: Optional[str] = None         # "bw" | "color"
    duplex_mode: Optional[str] = None        # "single" | "double"
    paper_size: Optional[str] = None         # "A4" | "A3" | "Letter" | "Legal"
    page_range: Optional[str] = None         # e.g. "1-10", "1", "REST", "all"
    collate: Optional[bool] = None
    binding: Optional[bool] = None
    staple: Optional[bool] = None
    is_sets: bool = False
    label: str = ""

    def has_variant_signal(self) -> bool:
        return any([
            self.copies is not None,
            self.color_mode is not None,
            self.page_range is not None,
        ])

    def has_any_setting(self) -> bool:
        return any([
            self.copies is not None,
            self.color_mode is not None,
            self.duplex_mode is not None,
            self.paper_size is not None,
            self.page_range is not None,
            self.collate is not None,
            self.binding is not None,
            self.staple is not None,
        ])

    def to_dict(self) -> dict:
        return {
            "copies": self.copies,
            "color_mode": self.color_mode,
            "duplex_mode": self.duplex_mode,
            "paper_size": self.paper_size,
            "page_range": self.page_range,
            "collate": self.collate,
            "binding": self.binding,
            "staple": self.staple,
            "is_sets": self.is_sets,
            "label": self.label,
        }


@dataclass
class ParsedCommand:
    intent: str = "unknown"  # start | cancel | status | help | instructions | unknown
    raw_text: str = ""
    target_job_ref: Optional[str] = None     # e.g., "1", "XF-1002"
    copies: Optional[int] = None
    copies_ambiguous: bool = False
    color_mode: Optional[str] = None         # "bw" | "color"
    color_ambiguous: bool = False
    duplex_mode: Optional[str] = None        # "single" | "double"
    duplex_ambiguous: bool = False
    paper_size: Optional[str] = None         # "A4" | "A3" | "Letter" | "Legal"
    page_range: Optional[str] = None         # e.g., "1-10" or "1-3, 5"
    page_range_invalid: bool = False
    collate: Optional[bool] = None
    binding: Optional[bool] = None
    staple: Optional[bool] = None
    is_sets: bool = False
    items: List[ParsedItem] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def has_any_setting(self) -> bool:
        return bool(self.items) or any([
            self.copies is not None,
            self.color_mode is not None,
            self.duplex_mode is not None,
            self.paper_size is not None,
            self.page_range is not None,
            self.collate is not None,
            self.binding is not None,
            self.staple is not None,
        ])

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "raw_text": self.raw_text,
            "target_job_ref": self.target_job_ref,
            "copies": self.copies,
            "copies_ambiguous": self.copies_ambiguous,
            "color_mode": self.color_mode,
            "color_ambiguous": self.color_ambiguous,
            "duplex_mode": self.duplex_mode,
            "duplex_ambiguous": self.duplex_ambiguous,
            "paper_size": self.paper_size,
            "page_range": self.page_range,
            "page_range_invalid": self.page_range_invalid,
            "collate": self.collate,
            "binding": self.binding,
            "staple": self.staple,
            "is_sets": self.is_sets,
            "items": [it.to_dict() for it in self.items],
            "notes": self.notes,
        }


def _extract_word_num(token: str) -> Optional[int]:
    token = token.lower().strip()
    if token.isdigit():
        val = int(token)
        return val if val >= 0 else None
    return _WORD_NUMBERS.get(token)


def parse_page_range(text: str) -> tuple[Optional[str], bool]:
    """Extract normalized page range like '1-10', '1-3, 5', or 'REST' from text."""
    patterns = [
        r"\b(?:pages?|pgs?|pp?)\.?\s*(?:no\.?\s*)?(\d+(?:\s*(?:-|to|–|—)\s*\d+)?(?:\s*(?:,|and|&)\s*\d+(?:\s*(?:-|to|–|—)\s*\d+)?)*)\s*(?:only)?",
        r"\bonly\s+(?:pages?|pgs?)?\s*(\d+(?:\s*(?:-|to|–|—)\s*\d+)?(?:\s*(?:,|and|&)\s*\d+(?:\s*(?:-|to|–|—)\s*\d+)?)*)",
        r"\bfrom\s+(?:page\s*)?(\d+)\s+(?:to|till|-)\s+(\d+)\b",
    ]
    for idx, pattern in enumerate(patterns):
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if not m:
            continue
        if idx == 2:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= 0 or b <= 0 or a > b:
                return None, True
            return f"{a}-{b}", False

        raw_expr = m.group(1)
        raw_expr = re.sub(r"\s*(?:and|&)\s*", ",", raw_expr, flags=re.IGNORECASE)
        raw_expr = re.sub(r"\s*(?:to|–|—)\s*", "-", raw_expr, flags=re.IGNORECASE)
        segments = []
        for part in raw_expr.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                a_s, b_s = part.split("-", 1)
                a, b = int(a_s.strip()), int(b_s.strip())
                if a <= 0 or b <= 0 or a > b:
                    return None, True
                segments.append(f"{a}-{b}")
            else:
                p = int(part)
                if p <= 0:
                    return None, True
                segments.append(str(p))
        if segments:
            return ", ".join(segments), False

    if _REST_PAGES_REGEX.search(text):
        return "REST", False
    # Recognize "first page", "1st page", "front page", "cover page" as page 1
    if re.search(r"\b(?:first|1st|front|cover|title)\s+page\b", text, flags=re.IGNORECASE):
        return "1", False
    if re.search(r"\ball\s+pages?\b", text, flags=re.IGNORECASE):
        return "all", False
    return None, False


def _parse_single_clause(text: str) -> ParsedCommand:
    """Parse one clause without multi-variant splitting."""
    lower = text.lower()
    parsed = ParsedCommand(raw_text=text.strip())

    # Page range first (so numbers inside page ranges aren't confused with copy count)
    page_range, range_invalid = parse_page_range(lower)
    if range_invalid:
        parsed.page_range_invalid = True
        parsed.notes.append("Invalid page range specified.")
    elif page_range:
        parsed.page_range = page_range

    # Remove page-range phrases before scanning for copy counts
    stripped_for_copies = re.sub(
        r"\b(?:pages?|pgs?|pp?)\.?\s*(?:no\.?\s*)?\d+(?:\s*(?:-|to|–|—|,|and|&)\s*\d+)*\s*(?:only)?",
        " ",
        lower,
    )
    stripped_for_copies = re.sub(r"\bfrom\s+\d+\s+(?:to|till|-)\s+\d+\b", " ", stripped_for_copies)

    # Detect ambiguous ranges for copies like "2 or 3 copies" or "5-10 copies"
    if re.search(r"\b\d+\s*(?:or|to|-|/)\s*\d+\s*(?:cop(?:y|ies)|sets?|xerox|prints?)\b", stripped_for_copies):
        parsed.copies_ambiguous = True
        parsed.notes.append("Multiple copy quantities mentioned; ask customer to confirm exact number.")
    else:
        copy_matches: List[tuple[int, bool]] = []
        # e.g., "20 copies", "5 sets", "3 xerox", "2 color copies", "10 printouts"
        for m in re.finditer(
            rf"(?<!\w)({_COPY_WORD_PATTERN})\s+"
            r"(?:(?:b\s*&\s*w|b/w|bw|black\s*(?:and|&|n)\s*white|color|colour|col|rangin|rangeen|a4|a3|letter|legal|single|double|duplex|both|side|sided|ek|dono|normal|sada)\s+){0,3}"
            r"(cop(?:y|ies)|sets?|xerox|printouts?|prints?|nos?\.?)(?!\w)",
            stripped_for_copies,
        ):
            num = _extract_word_num(m.group(1))
            unit = m.group(2)
            if num is not None:
                is_set = unit.startswith("set")
                copy_matches.append((num, is_set))

        # Also "copies: 20" or "qty 10" or "copies = 5"
        if not copy_matches:
            for m in re.finditer(r"\b(?:cop(?:y|ies)|sets?|qty|quantity)\s*[:=-]?\s*(\d+)\b", stripped_for_copies):
                copy_matches.append((int(m.group(1)), m.group(0).startswith("set")))

        # Also "print 20" (if not followed by pages/size)
        if not copy_matches:
            m_bare = re.search(r"\b(?:print|make|need|want|nikal\w*)\s+(\d+)\b(?!\s*(?:to|-|st|nd|rd|th))", stripped_for_copies)
            if m_bare:
                copy_matches.append((int(m_bare.group(1)), False))

        # Also Hinglish shorthand like "ek b&w", "ek colour", "do rangin", "1 bw", "1 color"
        if not copy_matches:
            m_short = re.search(
                rf"(?<!\w)({_COPY_WORD_PATTERN})\s+"
                r"(?:(?:single|double|duplex|a4|a3|other|extra)\s+){0,2}"
                r"(?:b\s*&\s*w|b/w|bw|black\s*(?:and|&|n)\s*white|black\s*white|colou?r(?:ed)?|clr|rangin|rangeen|ब्लैक|रंगीन|कलर)",
                stripped_for_copies,
            )
            if m_short:
                num = _extract_word_num(m_short.group(1))
                if num is not None:
                    copy_matches.append((num, False))

        # Also trailing copy count right after colour like "a4 colour 1", "b&w 2"
        if not copy_matches:
            m_trail = re.search(
                r"(?:b\s*&\s*w|b/w|bw|black\s*(?:and|&|n)\s*white|black\s*white|colou?r(?:ed)?|clr|rangin|rangeen)\s*[:=-]?\s*(\d+)\b(?!\s*(?:side|sided|page|pg))",
                stripped_for_copies,
            )
            if m_trail:
                val = int(m_trail.group(1))
                if 0 < val <= 5000:
                    copy_matches.append((val, False))

        if len(copy_matches) > 1:
            unique_vals = {c for c, _ in copy_matches}
            if len(unique_vals) > 1:
                parsed.copies_ambiguous = True
                parsed.notes.append("Conflicting copy counts detected.")
            else:
                val, is_set = copy_matches[0]
                parsed.copies = val
                parsed.is_sets = is_set
        elif len(copy_matches) == 1:
            val, is_set = copy_matches[0]
            if val <= 0 or val > 5000:
                parsed.copies_ambiguous = True
                parsed.notes.append(f"Copy count ({val}) is out of safe range (1-5000).")
            else:
                parsed.copies = val
                parsed.is_sets = is_set
                if is_set:
                    parsed.collate = True

    # Color mode
    has_bw = bool(_BW_REGEX.search(text))
    has_color = bool(_COLOR_REGEX.search(text))
    if has_bw and has_color:
        parsed.color_ambiguous = True
        parsed.notes.append("Both black-and-white and colour mentioned.")
    elif has_color:
        parsed.color_mode = "color"
    elif has_bw:
        parsed.color_mode = "bw"

    # Duplex / single vs double sided
    has_double = bool(_DOUBLE_REGEX.search(text))
    has_single = bool(_SINGLE_REGEX.search(text))
    if has_double and has_single:
        parsed.duplex_ambiguous = True
        parsed.notes.append("Both single-sided and double-sided mentioned.")
    elif has_double:
        parsed.duplex_mode = "double"
    elif has_single:
        parsed.duplex_mode = "single"

    # Paper size
    if re.search(r"\ba3\b", lower):
        parsed.paper_size = "A3"
    elif re.search(r"\ba4\b", lower):
        parsed.paper_size = "A4"
    elif re.search(r"\blegal\b", lower):
        parsed.paper_size = "Legal"
    elif re.search(r"\bletter\b", lower):
        parsed.paper_size = "Letter"

    # Collation
    if re.search(r"\buncollated|not\s+collated|page\s+by\s+page\b", lower):
        parsed.collate = False
    elif re.search(r"\bcollated?|set\s*wise|in\s+order\b", lower):
        parsed.collate = True

    # Optional finishing
    if re.search(r"\b(?:spiral\s*bind(?:ing)?|bind(?:ing)?)\b", lower):
        parsed.binding = True
    if re.search(r"\b(?:staple[ds]?|pin(?:ned)?|stich|stitch)\b", lower):
        parsed.staple = True

    return parsed


def _split_variant_clauses(text: str) -> List[str]:
    """Split a message into candidate variant clauses without breaking 'black and white' or 'front and back'."""
    # Protect compound phrases that contain "and" / "&" / ","
    protected = text
    replacements = [
        (r"\bblack\s+(?:and|&|n)\s+white\b", "BLACK_AND_WHITE"),
        (r"\bb\s*&\s*w\b", "BW_TOKEN"),
        (r"\bfront\s+(?:and|&|/)\s+back\b", "FRONT_AND_BACK"),
        (r"\bwhite\s+(?:and|&)\s+black\b", "BLACK_AND_WHITE"),
        # Protect page list commas like "pages 1, 3, 5"
        (r"(\b(?:pages?|pgs?|pp?)\.?\s*\d+(?:\s*(?:-|to|–|—)\s*\d+)?)\s*,\s*(\d+)", r"\1__PGCOMMA__\2"),
    ]
    for pat, repl in replacements:
        protected = re.sub(pat, repl, protected, flags=re.IGNORECASE)

    # Insert clean separators before implicit transitions when customers omit commas:
    # e.g. "1 bw 1 color", "1st page color rest bw 1 copy single side"
    protected = re.sub(
        r"(\b(?:bw_token|black_and_white|b/w|bw|colou?r(?:ed)?|clr|rangin|rangeen))\s+(?=(?:\d+|one|two|three|four|five|ek|do)\s+(?:bw_token|black_and_white|b/w|bw|colou?r(?:ed)?|clr|rangin|rangeen|cop(?:y|ies)|sets?)\b)",
        r"\1 ; ",
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(
        r"(\b(?:bw_token|black_and_white|b/w|bw|colou?r(?:ed)?|clr|rangin|rangeen))\s+(?=(?:rest|remaining|baaki|other\s+pages?)\b)",
        r"\1 ; ",
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(
        r"(\b(?:rest|remaining|baaki)(?:\s+pages?)?\s+(?:bw_token|black_and_white|b/w|bw|colou?r(?:ed)?|clr|rangin|rangeen))\s+(?=(?:\d+|one|two|three|ek|do)\s+cop(?:y|ies)\b)",
        r"\1 ; ",
        protected,
        flags=re.IGNORECASE,
    )

    # Split on explicit conjunctions / separators between print variants
    raw_parts = re.split(
        r"\s*(?:\n|;|\+|\b(?:and|aur|also|plus)\b|\s&\s|,\s*(?=(?:print\s+)?(?:"
        + _COPY_WORD_PATTERN
        + r"|1st|2nd|3rd|first|second|third|front|cover|rest|remaining|baaki|other\s+pages?|pages?|pgs?|b\s*&\s*w|bw_token|black_and_white|colou?r|rangin|rangeen|ब्लैक|रंगीन|कलर|बाकी)))"
        r"\s*",
        protected,
        flags=re.IGNORECASE,
    )

    # Restore protected tokens
    restored: List[str] = []
    for part in raw_parts:
        s = part.strip(" ,.")
        if not s:
            continue
        s = s.replace("BLACK_AND_WHITE", "black and white")
        s = s.replace("BW_TOKEN", "b&w")
        s = s.replace("FRONT_AND_BACK", "front and back")
        s = s.replace("__PGCOMMA__", ", ")
        restored.append(s)
    return restored


def _try_parse_multi_variant(raw: str) -> Optional[ParsedCommand]:
    """Detect and parse multi-variant requests like '1 copy B&W and 1 copy colour'."""
    # Special ordinal copy split: "print 2 copies B&W, 1st copy single, 2nd copy double"
    m_ord = re.findall(
        r"\b(?:1st|2nd|3rd|first|second|third)\s+copy\s+(single(?:\s*-?\s*sid(?:e|ed))?|double(?:\s*-?\s*sid(?:e|ed))?|duplex|both\s*-?\s*sid(?:e|ed)|colou?r|b\s*&\s*w|b/w|bw)\b",
        raw,
        flags=re.IGNORECASE,
    )
    if len(m_ord) >= 2:
        base_prefix = re.sub(
            r",?\s*\b(?:1st|2nd|3rd|first|second|third)\s+copy\s+[^,;]+",
            "",
            raw,
            flags=re.IGNORECASE,
        ).strip(" ,.")
        base = _parse_single_clause(base_prefix)
        ord_items: List[ParsedItem] = []
        for idx, tok in enumerate(m_ord, start=1):
            t_low = tok.lower()
            c_mode = "color" if "col" in t_low else ("bw" if ("b" in t_low and "both" not in t_low and "double" not in t_low) else base.color_mode)
            d_mode = "double" if ("double" in t_low or "duplex" in t_low or "both" in t_low) else ("single" if "single" in t_low else base.duplex_mode)
            lbl_c = "Colour" if c_mode == "color" else "B&W"
            lbl_d = "Double" if d_mode == "double" else "Single"
            ord_items.append(ParsedItem(
                copies=1,
                color_mode=c_mode,
                duplex_mode=d_mode,
                paper_size=base.paper_size,
                page_range=base.page_range or "all",
                collate=base.collate,
                binding=base.binding,
                staple=base.staple,
                label=f"{lbl_c} ({lbl_d})",
            ))
        return ParsedCommand(
            intent="instructions",
            raw_text=raw,
            copies=len(ord_items),
            color_mode=ord_items[0].color_mode,
            duplex_mode=ord_items[0].duplex_mode,
            paper_size=base.paper_size,
            page_range=base.page_range or "all",
            items=ord_items,
        )

    clauses = _split_variant_clauses(raw)
    if len(clauses) < 2:
        return None

    parsed_clauses = [_parse_single_clause(c) for c in clauses]

    # Identify clauses that actually describe a distinct print variant (color, copies, or page range)
    variant_indices = [
        i for i, pc in enumerate(parsed_clauses)
        if not pc.color_ambiguous and not pc.copies_ambiguous and not pc.duplex_ambiguous
        and (pc.color_mode is not None or pc.copies is not None or pc.page_range is not None)
    ]

    # Separate trailing/shared-modifier clauses like "single side, A4, 1 copy, spiral binding"
    shared_duplex = None
    shared_size = None
    shared_copies = None
    shared_collate = None
    shared_binding = None
    shared_staple = None

    has_color_or_page_clauses = sum(
        1 for pc in parsed_clauses
        if (pc.color_mode is not None or pc.page_range is not None)
    ) >= 2

    variant_clauses: List[ParsedCommand] = []
    for i, pc in enumerate(parsed_clauses):
        is_pure_modifier = (
            pc.color_mode is None
            and pc.page_range is None
            and any([
                pc.duplex_mode,
                pc.paper_size,
                pc.binding is not None,
                pc.staple is not None,
                pc.collate is not None,
                (has_color_or_page_clauses and pc.copies is not None),
            ])
        )

        if is_pure_modifier:
            if pc.duplex_mode and shared_duplex is None:
                shared_duplex = pc.duplex_mode
            if pc.paper_size and shared_size is None:
                shared_size = pc.paper_size
            if pc.copies is not None and shared_copies is None:
                shared_copies = pc.copies
            if pc.collate is not None and shared_collate is None:
                shared_collate = pc.collate
            if pc.binding is not None and shared_binding is None:
                shared_binding = pc.binding
            if pc.staple is not None and shared_staple is None:
                shared_staple = pc.staple
        elif pc.color_mode is not None or pc.copies is not None or pc.page_range is not None:
            variant_clauses.append(pc)

    # Also detect shared modifiers mentioned on just one of the variant clauses (e.g. "1 copy bw and 1 copy color double side A4")
    all_duplex = {vc.duplex_mode for vc in variant_clauses if vc.duplex_mode}
    all_sizes = {vc.paper_size for vc in variant_clauses if vc.paper_size}
    all_copies = {vc.copies for vc in variant_clauses if vc.copies is not None}
    if shared_duplex is None and len(all_duplex) == 1:
        shared_duplex = next(iter(all_duplex))
    if shared_size is None and len(all_sizes) == 1:
        shared_size = next(iter(all_sizes))
    if shared_copies is None and len(all_copies) == 1 and any(vc.page_range is not None for vc in variant_clauses):
        shared_copies = next(iter(all_copies))

    # Require at least 2 distinct variant clauses AND at least one differing attribute (color, page_range, duplex, size, copies)
    if len(variant_clauses) < 2:
        return None
    if any(vc.color_ambiguous or vc.copies_ambiguous or vc.duplex_ambiguous or vc.page_range_invalid for vc in variant_clauses):
        return None

    has_real_split = (
        len({vc.color_mode for vc in variant_clauses if vc.color_mode}) >= 2
        or len({vc.page_range for vc in variant_clauses if vc.page_range}) >= 2
        or len({vc.duplex_mode for vc in variant_clauses if vc.duplex_mode}) >= 2
        or len({vc.paper_size for vc in variant_clauses if vc.paper_size}) >= 2
    )
    if not has_real_split:
        return None

    items: List[ParsedItem] = []
    for idx, vc in enumerate(variant_clauses, start=1):
        c_mode = vc.color_mode
        d_mode = vc.duplex_mode or shared_duplex
        p_size = vc.paper_size or shared_size
        copies = vc.copies if vc.copies is not None else shared_copies
        p_range = vc.page_range or "all"
        collate = vc.collate if vc.collate is not None else shared_collate
        binding = vc.binding if vc.binding is not None else shared_binding
        staple = vc.staple if vc.staple is not None else shared_staple
        color_lbl = "Colour" if c_mode == "color" else ("B&W" if c_mode == "bw" else f"Set {idx}")
        page_lbl = "" if p_range == "all" else ("Rest" if p_range == "REST" else f"p.{p_range}")
        label = f"{color_lbl} ({page_lbl})" if page_lbl else f"{color_lbl} Set"
        items.append(ParsedItem(
            copies=copies,
            color_mode=c_mode,
            duplex_mode=d_mode,
            paper_size=p_size,
            page_range=p_range,
            collate=collate,
            binding=binding,
            staple=staple,
            is_sets=vc.is_sets,
            label=label,
        ))

    # Build a backwards-compatible summary ParsedCommand wrapping items[]
    first = items[0]
    cmd = ParsedCommand(
        intent="instructions",
        raw_text=raw,
        copies=sum(it.copies or 0 for it in items) or None,
        color_mode=first.color_mode,
        duplex_mode=first.duplex_mode,
        paper_size=first.paper_size,
        page_range=first.page_range if first.page_range != "REST" else "all",
        collate=shared_collate,
        binding=shared_binding,
        staple=shared_staple,
        items=items,
    )
    return cmd


def parse_message(text: str) -> ParsedCommand:
    """Parse a customer WhatsApp message into a structured command or print instructions."""
    raw = (text or "").strip()
    parsed = ParsedCommand(raw_text=raw)
    if not raw:
        return parsed

    # Strip trailing punctuation ONLY for exact command checks ("START." / "CANCEL!")
    cleaned_cmd = re.sub(r"[.!\s]+$", "", raw).strip()
    upper_cmd = cleaned_cmd.upper()

    # --- Rule 3: Exact START command (or START <index|XF-xxxx> for multi-job selection) ---
    if upper_cmd == "START":
        parsed.intent = "start"
        return parsed

    m_start_ref = re.match(r"^START\s+#?(XF-\d+|\d+)$", upper_cmd)
    if m_start_ref:
        parsed.intent = "start"
        parsed.target_job_ref = m_start_ref.group(1)
        return parsed

    # --- CANCEL command (or CANCEL <index|XF-xxxx> / CANCEL ALL) ---
    if upper_cmd == "CANCEL":
        parsed.intent = "cancel"
        return parsed

    m_cancel_ref = re.match(r"^CANCEL\s+#?(XF-\d+|\d+|ALL)$", upper_cmd)
    if m_cancel_ref:
        parsed.intent = "cancel"
        parsed.target_job_ref = m_cancel_ref.group(1)
        return parsed

    # --- STATUS / HELP ---
    if upper_cmd in {"STATUS", "CHECK STATUS", "MY STATUS", "JOB STATUS"}:
        parsed.intent = "status"
        return parsed
    if upper_cmd in {"HELP", "HI", "HELLO", "HEY", "MENU", "INFO", "RATES", "PRICE", "PRICES"}:
        parsed.intent = "help"
        return parsed

    # --- Try Multi-Variant Parsing First ("1 copy B&W and 1 copy colour", "page 1 colour, rest B&W") ---
    multi = _try_parse_multi_variant(raw)
    if multi is not None:
        return multi

    # --- Fallback: Single-Clause Parsing (preserves strict ambiguity detection!) ---
    parsed = _parse_single_clause(raw)

    # If the user sent "start" inside a sentence like "please start printing 5 copies"
    # NEVER treat it as START command! Flag a helpful note instead.
    if re.search(r"\bstart\b", raw.lower()) and not parsed.has_any_setting():
        parsed.notes.append("To prevent accidental printing, please reply with the exact word START only.")

    if parsed.has_any_setting() or parsed.copies_ambiguous or parsed.color_ambiguous or parsed.duplex_ambiguous or parsed.page_range_invalid:
        parsed.intent = "instructions"
    else:
        parsed.intent = "unknown"

    return parsed

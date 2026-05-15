from __future__ import annotations

import argparse
import csv
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


FIELDS = [
    "ID",
    "Tipo",
    "SKU",
    "Superior",
    "Nombre",
    "Precio normal",
    "Imágenes",
    "Descripción corta",
    "Descripción",
    "Posición",
    "¿Existencias?",
    "Nombre del atributo 1",
    "Valor(es) del atributo 1",
    "Atributo por defecto 1",
]

SKU_RE = re.compile(r"\b(?:[A-Z]{2}\d{2}|\d{4}|[A-Z]{2}\d{1,2})\s+\d{3}\s+\d{4}\b")
PRICE_RE = re.compile(r"(?<!\S)(?:\d{1,3}(?:\.\d{3})*|\d+),\d{2}(?:\s*€)?(?!\S)")
SAME_LINE_RE = re.compile(
    r"(?P<name>.*?)"
    r"(?P<sku>(?:[A-Z]{2}\d{2}|\d{4}|[A-Z]{2}\d{1,2})\s+\d{3}\s+\d{4})"
    r"\s+(?P<siniva>(?:\d{1,3}(?:\.\d{3})*|\d+),\d{2})"
    r"\s+(?P<coniva>(?:\d{1,3}(?:\.\d{3})*|\d+),\d{2})(?:\s*€)?"
)

BAD_NAME_WORDS = {
    "referencia",
    "precio",
    "preci",
    "sin iva",
    "con iva",
    "unidad",
    "dimensiones",
    "características",
    "caracteristicas",
    "long. de corte",
    "peso",
    "paso",
    "minutos",
    "cortes",
    "incluidos",
    "certificado",
}

# Words/phrases that indicate a line is a table header or spec row, NOT a description
TABLE_HEADER_WORDS = {
    "sin iva", "con iva", "referencia", "precio (",
    "unidad", "capacidad de", "tensión nominal", "tensión máx",
    "potencia (", "cilindrada", "rendimiento", "velocidad nominal",
    "nivel de presión", "nivel de potencia",
    "longitud del", "peso del conjunto", "relación peso",
    "paso de la cadena", "tipo de cadena", "espada ligera",
    "batería recomendada", "tiempo de trabajo", "tiempo de carga",
    "tiempo de funcionamiento", "superficie máxima",
}

# Spec-like patterns (multi-column table artifacts)
SPEC_REPEAT_RE = re.compile(
    r"(?:\b[A-Z][A-Z0-9]{1,5}\b\s*){4,}"  # 4+ consecutive uppercase codes
)
FOOTNOTE_RE = re.compile(r"^\d{1,2}\s+[A-ZÁÉÍÓÚÜÑ]")  # "1 Explicación..."


@dataclass
class Candidate:
    sku: str
    name: str
    price: str
    page: int
    line: int
    source: str
    raw: str
    description: str = ""
    category: str = ""
    characteristics: str = ""


def clean_text(value: str) -> str:
    value = value.replace("\x0c", " ").replace("\u0008", " ")
    value = value.replace("â‚¬", "€").replace("Ã—", "x")
    value = re.sub(r"\s+", " ", value).strip(" -\t")
    value = value.replace("NUEVO ", "").replace("NUEVO", "").strip()
    return value


def clean_price(value: str) -> str:
    value = value.replace("€", "").strip()
    return value


def looks_bad_name(value: str) -> bool:
    cleaned = clean_text(value).lower()
    if not cleaned or len(cleaned) < 2:
        return True
    if any(word in cleaned for word in BAD_NAME_WORDS):
        return True
    if SKU_RE.search(cleaned) or PRICE_RE.search(cleaned):
        return True
    if len(cleaned) > 80:
        return True
    if cleaned.startswith("(") or cleaned[0].isdigit():
        return True
    if "×" in cleaned or re.fullmatch(r"[\d\s,.x×]+cm", cleaned):
        return True
    return False


# Common Spanish 2-word pairs that legitimately repeat in text
_COMMON_BIGRAMS = {
    "de la", "de los", "de las", "de un", "de una", "y de", "a la", "a los",
    "en el", "en la", "en los", "con el", "con la", "para el", "para la",
    "que se", "que el", "que la", "por el", "por la", "del sistema",
    "de carga", "de corte", "de trabajo",
}


def _has_repeated_phrase(text: str) -> bool:
    """True if any 2- or 3-word sequence appears at least twice (multi-column artifact)."""
    words = text.lower().split()
    # ---- 2-word repetitions (skip common connector pairs) ----
    if len(words) >= 6:
        seen2: set[str] = set()
        for i in range(len(words) - 1):
            phrase = " ".join(words[i : i + 2])
            if phrase in _COMMON_BIGRAMS:
                continue
            if phrase in seen2:
                return True
            seen2.add(phrase)
    # ---- 3-word repetitions ----
    if len(words) >= 7:
        seen3: set[str] = set()
        for i in range(len(words) - 2):
            phrase = " ".join(words[i : i + 3])
            if phrase in seen3:
                return True
            seen3.add(phrase)
    return False


def is_descriptive(line: str) -> bool:
    """Returns True if the line looks like a real product description sentence."""
    # Work on the ORIGINAL line to catch control characters before clean_text removes them
    raw = line.strip()
    # Skip lines with control characters (BEL \x07, BS \x08, etc.) used in footnotes
    if re.search(r"[\x00-\x09\x0b-\x1f]", raw):
        return False
    # Skip soft-hyphen lines (multi-column marketing artifacts from PDF layout)
    if "\u00ad" in raw:
        return False

    text = clean_text(raw).strip()
    if not text or len(text) < 20:
        return False
    # Skip bullet-point / symbol-prefixed lines OR lines containing ●/•/⬤ anywhere
    if text[:1] in ("●", "•", "○", "▶", "–", "—", "*", "†", "‡") or "●" in text or "•" in text or "⬤" in text:
        return False
    # Skip footnote lines: "1 Explicación...", "2 Los tiempos indicados..."
    if re.match(r"^\d{1,2}\s", text) and re.search(r"[a-záéíóúüñ]{4,}", text[:30]):
        return False
    # Skip page/section header lines (contain pipe separator like "Sistema X | Sección Y")
    if "|" in text:
        return False
    # Skip lines that are just the word "Descripción" (table column header in catalog)
    if re.search(r"\bDescripción\b", text):
        return False
    # Must have actual alphabetic content
    if not re.search(r"[A-Za-záéíóúüñÁÉÍÓÚÜÑ]{3,}", text):
        return False
    # Skip table header / spec rows
    low = text.lower()
    if any(h in low for h in TABLE_HEADER_WORDS):
        return False
    # Catch extra spec-label patterns (dimension/spec lines)
    if re.search(r"\blongitud\b.*\btipo\b|\bcm\)\s*\d", low):
        return False
    # Skip lines with prices or SKUs
    if SKU_RE.search(text) or PRICE_RE.search(text):
        return False
    # Skip multi-column spec artifacts (4+ consecutive uppercase codes)
    if SPEC_REPEAT_RE.search(text):
        return False
    # Skip lines where the same 3-word sequence appears twice (multi-column artifact)
    if _has_repeated_phrase(text):
        return False
    # Must have at least 3 meaningful words
    words = re.findall(r"[A-Za-záéíóúüñÁÉÍÓÚÜÑ]{3,}", text)
    if len(words) < 3:
        return False
    # Ratio of alphabetic chars vs total must be high enough (real sentences)
    alpha_count = len(re.sub(r"[^A-Za-záéíóúüñÁÉÍÓÚÜÑ]", "", text))
    if alpha_count / max(len(text), 1) < 0.38:
        return False
    # Skip spec-label rows (lots of nouns without Spanish connectors)
    connectors = re.findall(
        r"\b(de|del|para|con|sin|por|que|una?|las?|los?|se|es|son|en|y|o|al|el|la|un|su|sus)\b",
        low,
    )
    if len(words) > 4 and len(connectors) == 0:
        return False
    return True


def extract_category_from_page(lines: list[str]) -> str:
    """
    Extract the section/category label from the page header.
    Uses the RAW (non-cleaned) line so that multiple spaces are preserved,
    allowing the regex to detect page-number headers like:
        '36        Motosierras, mini sierras...'
    Falls back to detecting standalone section-title lines.
    """
    for raw_line in lines[:14]:
        raw = raw_line.rstrip()
        if not raw.strip():
            continue
        # Pattern 1: page number + 4+ spaces + category text (raw line)
        m = re.match(r"^(\d{1,3})\s{4,}(.+)", raw)
        if m:
            cat = clean_text(m.group(2)).strip()
            cat = re.split(r"\s*\|\s*", cat)[0].strip()
            if len(cat) > 5 and not PRICE_RE.search(cat) and not SKU_RE.search(cat):
                return cat
        # Pattern 2: standalone section title (no page number)
        # e.g. "Sistema AP", "Accesorios del sistema AS"
        cleaned = clean_text(raw).strip()
        if (
            5 < len(cleaned) < 80
            and not re.search(r"\d", cleaned)        # no digits
            and not PRICE_RE.search(cleaned)
            and not SKU_RE.search(cleaned)
            and not any(h in cleaned.lower() for h in TABLE_HEADER_WORDS)
        ):
            words = re.findall(r"[A-Za-záéíóúüñÁÉÍÓÚÜÑ]{3,}", cleaned)
            if len(words) >= 2:
                return cleaned
    return ""


def extract_product_description(lines: list[str], sku_line_idx: int) -> str:
    """
    Extract a real product description from the lines surrounding the SKU position.
    Searches UP TO 25 lines before and 7 lines after the SKU line.
    Table-header lines are skipped (not a stop signal) so descriptions that
    appear above the price table are still reachable.
    """
    desc_parts: list[str] = []

    # ---- Search BEFORE the SKU line (up to 25 lines, skip headers, stop at other SKUs) ----
    for idx in range(sku_line_idx - 1, max(-1, sku_line_idx - 25), -1):
        text = clean_text(lines[idx]).strip()
        if not text:
            continue
        # Stop if we hit another product's SKU (new product above this one)
        if SKU_RE.search(text) and idx < sku_line_idx - 2:
            break
        # Table-header lines are NOT descriptive but don't stop the search —
        # is_descriptive() will already filter them out.
        if is_descriptive(lines[idx]):
            desc_parts.insert(0, text)
        if len(" ".join(desc_parts)) > 300:
            break

    # ---- Search AFTER the SKU line (first descriptive line found) ----
    for idx in range(sku_line_idx + 1, min(len(lines), sku_line_idx + 7)):
        text = clean_text(lines[idx]).strip()
        if not text:
            continue
        if SKU_RE.search(text):
            break
        if is_descriptive(lines[idx]):
            desc_parts.append(text)
            break

    result = " ".join(desc_parts).strip()
    # Drop very short fragments — they're usually partial lines, not real descriptions
    return result if len(result) >= 35 else ""


def split_pages(text: str) -> list[list[str]]:
    return [page.splitlines() for page in text.split("\f")]


def extract_segment(line: str, col: int, width: int = 34) -> str:
    start = max(0, col - width // 2)
    end = min(len(line), col + width // 2)
    return clean_text(line[start:end])

def extract_characteristics_for_column(lines: list[str], start_idx: int, col: int) -> str:
    chars = []
    for idx in range(start_idx - 1, max(-1, start_idx - 45), -1):
        line = lines[idx]
        val = extract_segment(line, col, width=34).strip()
        if not val:
            continue
            
        left_str = line[:60]
        m = re.match(r"^ {0,6}([A-Za-zÁÉÍÓÚÜÑáéíóúüñ].+?)(?: {2,}|\t|$)", left_str)
        left_label = m.group(1).strip() if m else ""
        
        if not left_label and idx - 1 >= 0:
            m_above = re.match(r"^ {0,6}([A-Za-zÁÉÍÓÚÜÑáéíóúüñ].+?)(?: {2,}|\t|$)", lines[idx-1][:60])
            if m_above: left_label = m_above.group(1).strip()
        if not left_label and idx + 1 < len(lines):
            m_below = re.match(r"^ {0,6}([A-Za-zÁÉÍÓÚÜÑáéíóúüñ].+?)(?: {2,}|\t|$)", lines[idx+1][:60])
            if m_below: left_label = m_below.group(1).strip()
                
        if left_label and val:
            lower_label = left_label.lower()
            if any(x in lower_label for x in ["referencia", "precio", "características", "sin iva", "con iva"]):
                continue
            if len(left_label) < 3:
                continue
            
            # Clean label
            clean_label = re.sub(r" \d( \([^)]+\))", r"\1", left_label)
            clean_label = re.sub(r" \d$", "", clean_label)
            
            # Skip if value looks like a header (e.g., GS 461) instead of a feature
            if re.match(r"^[A-Z]{2,}\s*\d+", val):
                continue
                
            chars.insert(0, f"{clean_label}: {val}")
            
    # Deduplicate keeping order
    seen = set()
    final_chars = []
    for c in chars:
        if c not in seen:
            seen.add(c)
            final_chars.append(c)
            
    return " | ".join(final_chars)

def infer_name_from_column(lines: list[str], line_index: int, col: int) -> str:
    choices: list[tuple[int, int, str]] = []
    for idx in range(line_index - 1, max(-1, line_index - 42), -1):
        segment = extract_segment(lines[idx], col)
        if looks_bad_name(segment):
            continue
        score = 1
        letters = re.sub(r"[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", "", segment)
        if letters and letters.upper() == letters:
            score += 4
        if re.search(r"\b[A-Z]{1,4}\s*\d{1,4}(?:[- ][A-Z0-9]+)?\b", segment):
            score += 3
        if len(segment) <= 35:
            score += 1
        if "●" in segment or "•" in segment:
            score -= 4
        if segment[:1].islower() or "." in segment:
            score -= 3
        if re.search(r"\b(cm|mm|min|kW|kg|KWh)\b", segment, re.I):
            score -= 3
        choices.append((score, idx, segment))
    if not choices:
        return ""
    choices.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return choices[0][2] if choices[0][0] > 0 else ""


def infer_name_from_previous_rows(lines: list[str], line_index: int) -> str:
    for idx in range(line_index - 1, max(-1, line_index - 12), -1):
        text = clean_text(lines[idx])
        if not looks_bad_name(text):
            return text
    return ""


def nearest_price(prices: list[re.Match[str]], col: int) -> str:
    if not prices:
        return ""
    match = min(prices, key=lambda item: abs(item.start() - col))
    return clean_price(match.group(0))


def extract_same_line(lines: list[str], page_no: int) -> list[Candidate]:
    rows: list[Candidate] = []
    last_named = ""
    category = extract_category_from_page(lines)

    for idx, line in enumerate(lines):
        for match in SAME_LINE_RE.finditer(line):
            prefix = clean_text(match.group("name"))
            name = prefix if not looks_bad_name(prefix) else ""
            if not name:
                name = infer_name_from_column(lines, idx, match.start("sku"))
            if looks_bad_name(name):
                name = ""
            if not name:
                name = infer_name_from_previous_rows(lines, idx)
            if name:
                last_named = name
            else:
                name = last_named

            description = extract_product_description(lines, idx)

            rows.append(
                Candidate(
                    sku=match.group("sku"),
                    name=name,
                    price=clean_price(match.group("coniva")),
                    page=page_no,
                    line=idx + 1,
                    source="linea",
                    raw=clean_text(line),
                    description=description,
                    category=category,
                )
            )
    return rows


def extract_stacked_reference_tables(lines: list[str], page_no: int) -> list[Candidate]:
    rows: list[Candidate] = []
    category = extract_category_from_page(lines)

    for idx, line in enumerate(lines):
        skus = list(SKU_RE.finditer(line))
        if not skus:
            continue
        if "Referencia" not in line and len(skus) < 2:
            continue

        con_iva_line = ""
        for follow in lines[idx + 1 : idx + 8]:
            if "Con IVA" in follow or "con IVA" in follow:
                con_iva_line = follow
                break
        if not con_iva_line:
            continue

        prices = list(PRICE_RE.finditer(con_iva_line))
        if not prices:
            continue

        description = extract_product_description(lines, idx)

        for sku_match in skus:
            col_center = sku_match.start() + len(sku_match.group(0)) // 2
            name = infer_name_from_column(lines, idx, sku_match.start())
            if not name:
                name = infer_name_from_previous_rows(lines, idx)
                
            characteristics = extract_characteristics_for_column(lines, idx, col_center)
            
            rows.append(
                Candidate(
                    sku=sku_match.group(0),
                    name=name,
                    price=nearest_price(prices, sku_match.start()),
                    page=page_no,
                    line=idx + 1,
                    source="tabla",
                    raw=clean_text(line + " / " + con_iva_line),
                    description=description,
                    category=category,
                    characteristics=characteristics
                )
            )
    return rows


def merge_candidates(candidates: list[Candidate]) -> list[Candidate]:
    by_sku: dict[str, Candidate] = {}
    for item in candidates:
        existing = by_sku.get(item.sku)
        if existing is None:
            by_sku[item.sku] = item
            continue
        existing_score = (
            int(bool(existing.name))
            + int(existing.source == "linea")
            + int(bool(existing.description))
        )
        item_score = (
            int(bool(item.name))
            + int(item.source == "linea")
            + int(bool(item.description))
        )
        if item_score > existing_score:
            by_sku[item.sku] = item
        elif item_score == existing_score and (item.description or item.characteristics):
            # Keep existing but copy the description and characteristics
            by_sku[item.sku] = Candidate(
                sku=existing.sku,
                name=existing.name,
                price=existing.price,
                page=existing.page,
                line=existing.line,
                source=existing.source,
                raw=existing.raw,
                description=item.description or existing.description,
                category=existing.category or item.category,
                characteristics=item.characteristics or existing.characteristics
            )
    return sorted(by_sku.values(), key=lambda item: (item.page, item.line, item.sku))


def extract_catalog(text: str) -> list[Candidate]:
    candidates: list[Candidate] = []
    for page_no, lines in enumerate(split_pages(text), start=1):
        candidates.extend(extract_same_line(lines, page_no))
        candidates.extend(extract_stacked_reference_tables(lines, page_no))
    return merge_candidates(candidates)


def write_csv(rows: list[Candidate], output_path: Path, default_stock: str) -> None:
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, delimiter=";")
        writer.writeheader()
        for pos, item in enumerate(rows, start=1):
            name = item.name or f"STIHL {item.sku}"

            # Build short description: extracted text or empty
            short_desc = item.description

            # Build long description: category + technical origin
            long_desc_parts = []
            if item.category:
                long_desc_parts.append(f"Categoría: {item.category}.")
            long_desc_parts.append(
                f"Extraído de tarifa STIHL 2026, página {item.page}, línea {item.line}."
            )
            
            if item.characteristics:
                chars_html = "<ul>" + "".join(f"<li>{c}</li>" for c in item.characteristics.split(" | ") if c) + "</ul>"
                long_desc_parts.append(f"<br><strong>Características Técnicas:</strong>{chars_html}")
                
            long_desc = " ".join(long_desc_parts)

            writer.writerow(
                {
                    "ID": pos,
                    "Tipo": "simple",
                    "SKU": item.sku,
                    "Superior": "",
                    "Nombre": name,
                    "Precio normal": item.price,
                    "Imágenes": "",
                    "Descripción corta": short_desc,
                    "Descripción": long_desc,
                    "Posición": pos,
                    "¿Existencias?": default_stock,
                    "Nombre del atributo 1": "",
                    "Valor(es) del atributo 1": "",
                    "Atributo por defecto 1": "",
                }
            )


def write_review(rows: list[Candidate], output_path: Path) -> None:
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(
            ["SKU", "Nombre", "Precio normal", "Descripción extraída", "Características", "Categoría", "Página", "Línea", "Método", "Texto origen"]
        )
        for item in rows:
            writer.writerow(
                [item.sku, item.name, item.price, item.description, item.characteristics, item.category, item.page, item.line, item.source, item.raw]
            )


def ensure_text(pdf_path: Path, text_path: Path) -> str:
    if text_path.exists() and text_path.stat().st_size:
        return text_path.read_text(encoding="utf-8", errors="replace")
    subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf_path), str(text_path)],
        check=True,
    )
    return text_path.read_text(encoding="utf-8", errors="replace")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extrae referencias STIHL 2026 a CSV WooCommerce.")
    parser.add_argument("--pdf", type=Path, default=Path(r"c:\Users\PC02\Downloads\2.0 STIHL TARIFA 2026 baja (1).pdf"))
    parser.add_argument("--text", type=Path, default=Path("stihl_tarifa_2026.txt"))
    parser.add_argument("--output", type=Path, default=Path("stihl_productos_woocommerce.csv"))
    parser.add_argument("--review", type=Path, default=Path("stihl_productos_revision.csv"))
    parser.add_argument("--stock", default="1", help="Valor por defecto para la columna ¿Existencias?")
    args = parser.parse_args()

    text = ensure_text(args.pdf, args.text)
    rows = extract_catalog(text)
    write_csv(rows, args.output, args.stock)
    write_review(rows, args.review)
    print(f"Productos extraídos: {len(rows)}")
    print(f"CSV WooCommerce: {args.output}")
    print(f"CSV revisión: {args.review}")

    # Summary stats
    with_desc = sum(1 for r in rows if r.description)
    with_cat = sum(1 for r in rows if r.category)
    print(f"Productos con descripción: {with_desc} / {len(rows)}")
    print(f"Productos con categoría: {with_cat} / {len(rows)}")


if __name__ == "__main__":
    main()

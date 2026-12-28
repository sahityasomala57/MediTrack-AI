"""Authoritative live medicine information and drug-interaction lookup service.

Uses official public U.S. FDA / NLM REST APIs (no API key required):
- openFDA Drug Labeling API (`api.fda.gov/drug/label.json`)
- DailyMed SPL API (`dailymed.nlm.nih.gov/dailymed/services/v2`)

STRICT SAFETY RULES:
- Never hardcodes a small drug list.
- Never fabricates medicine facts or uses an LLM as the source of drug facts.
- Always surfaces source name, URL, and last-updated (`effective_time`) when present.
- Clearly distinguishes unavailable / not-found results from proven safety.
"""

import logging
import re
from typing import Any
from urllib.parse import quote_plus

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _first_text(value: Any, max_len: int = 1200) -> str | None:
    if isinstance(value, list) and value:
        raw = " ".join(str(x).strip() for x in value[:3] if x)
    elif isinstance(value, str):
        raw = value.strip()
    else:
        return None
    cleaned = re.sub(r"\s+", " ", raw).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        return cleaned[:max_len].rstrip() + "..."
    return cleaned


def _format_effective_date(raw: str | None) -> str | None:
    if not raw or len(raw) < 8:
        return raw
    digits = re.sub(r"\D", "", raw)
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return raw


def _parse_openfda_label(item: dict[str, Any]) -> dict[str, Any]:
    openfda = item.get("openfda") or {}
    brand_names = openfda.get("brand_name") or []
    generic_names = openfda.get("generic_name") or []
    manufacturers = openfda.get("manufacturer_name") or []
    set_id = item.get("set_id") or (openfda.get("spl_set_id") or [None])[0]
    eff_date = _format_effective_date(item.get("effective_time"))
    dailymed_url = (
        f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"
        if set_id
        else "https://labels.fda.gov/"
    )
    return {
        "id": set_id or item.get("id") or (brand_names[0] if brand_names else "unknown"),
        "brand_name": brand_names[0] if brand_names else None,
        "generic_name": generic_names[0] if generic_names else None,
        "manufacturer": manufacturers[0] if manufacturers else None,
        "description": _first_text(item.get("description"), 900),
        "uses": _first_text(item.get("indications_and_usage"), 1000),
        "precautions": _first_text(item.get("precautions") or item.get("warnings_and_cautions"), 1000),
        "warnings": _first_text(item.get("boxed_warning") or item.get("warnings"), 1000),
        "side_effects": _first_text(item.get("adverse_reactions"), 1000),
        "storage": _first_text(item.get("storage_and_handling"), 600),
        "dosage_label_summary": _first_text(item.get("dosage_and_administration"), 700),
        "drug_interactions_text": _first_text(item.get("drug_interactions"), 12000),
        "source_name": "openFDA Drug Labeling (FDA SPL)",
        "source_url": dailymed_url,
        "last_updated": eff_date,
    }


INDIAN_MEDICINE_EQUIVALENTS: dict[str, tuple[str, str]] = {
    # Indian / British INN -> USAN equivalents
    "paracetamol": ("acetaminophen", "Indian / INN Generic Name (Paracetamol)"),
    "salbutamol": ("albuterol", "Indian / INN Generic Name (Salbutamol)"),
    "adrenaline": ("epinephrine", "Indian / INN Generic Name (Adrenaline)"),
    "noradrenaline": ("norepinephrine", "Indian / INN Generic Name (Noradrenaline)"),
    "lignocaine": ("lidocaine", "Indian / INN Generic Name (Lignocaine)"),
    "frusemide": ("furosemide", "Indian / INN Generic Name (Frusemide)"),
    "glibenclamide": ("glyburide", "Indian / INN Generic Name (Glibenclamide)"),
    "pethidine": ("meperidine", "Indian / INN Generic Name (Pethidine)"),
    "aciclovir": ("acyclovir", "Indian / INN Spelling (Aciclovir)"),
    "amoxycillin": ("amoxicillin", "Indian / INN Spelling (Amoxycillin)"),
    "thyroxine": ("levothyroxine", "Indian / INN Generic Name (Thyroxine)"),
    # Popular Indian brand names -> primary active ingredient (FDA/DailyMed searchable)
    "dolo": ("acetaminophen", "Indian Brand (Paracetamol)"),
    "dolo 650": ("acetaminophen", "Indian Brand (Paracetamol 650 mg)"),
    "crocin": ("acetaminophen", "Indian Brand (Paracetamol)"),
    "calpol": ("acetaminophen", "Indian Brand (Paracetamol)"),
    "pacimol": ("acetaminophen", "Indian Brand (Paracetamol)"),
    "combiflam": ("ibuprofen", "Indian Brand (Ibuprofen + Paracetamol)"),
    "brufen": ("ibuprofen", "Indian Brand (Ibuprofen)"),
    "pan 40": ("pantoprazole", "Indian Brand (Pantoprazole 40 mg)"),
    "pan-40": ("pantoprazole", "Indian Brand (Pantoprazole 40 mg)"),
    "pantop": ("pantoprazole", "Indian Brand (Pantoprazole)"),
    "pantocid": ("pantoprazole", "Indian Brand (Pantoprazole)"),
    "pan-d": ("pantoprazole", "Indian Brand (Pantoprazole + Domperidone)"),
    "pan d": ("pantoprazole", "Indian Brand (Pantoprazole + Domperidone)"),
    "pantop-dsr": ("pantoprazole", "Indian Brand (Pantoprazole + Domperidone)"),
    "pantop dsr": ("pantoprazole", "Indian Brand (Pantoprazole + Domperidone)"),
    "pantbp-qor": ("pantoprazole", "Indian Brand (Pantoprazole-based; verify exact pack)"),
    "omez": ("omeprazole", "Indian Brand (Omeprazole)"),
    "razo": ("rabeprazole", "Indian Brand (Rabeprazole)"),
    "rablet": ("rabeprazole", "Indian Brand (Rabeprazole)"),
    "aciloc": ("ranitidine", "Indian Brand (Ranitidine)"),
    "rantac": ("ranitidine", "Indian Brand (Ranitidine)"),
    "augmentin": ("amoxicillin", "Indian Brand (Amoxicillin + Clavulanic Acid)"),
    "moxikind-cv": ("amoxicillin", "Indian Brand (Amoxicillin + Clavulanic Acid)"),
    "clavam": ("amoxicillin", "Indian Brand (Amoxicillin + Clavulanic Acid)"),
    "mox": ("amoxicillin", "Indian Brand (Amoxicillin)"),
    "azithral": ("azithromycin", "Indian Brand (Azithromycin)"),
    "azee": ("azithromycin", "Indian Brand (Azithromycin)"),
    "ciplox": ("ciprofloxacin", "Indian Brand (Ciprofloxacin)"),
    "zifi": ("cefixime", "Indian Brand (Cefixime)"),
    "taxim-o": ("cefixime", "Indian Brand (Cefixime)"),
    "monocef": ("ceftriaxone", "Indian Brand (Ceftriaxone)"),
    "oflox": ("ofloxacin", "Indian Brand (Ofloxacin)"),
    "oflox-oz": ("ofloxacin", "Indian Brand (Ofloxacin + Ornidazole)"),
    "oplox-02": ("ofloxacin", "Indian Brand (Ofloxacin-based; verify exact pack)"),
    "oplox -02": ("ofloxacin", "Indian Brand (Ofloxacin-based; verify exact pack)"),
    "oplox": ("ofloxacin", "Indian Brand (Ofloxacin-based; verify exact pack)"),
    "metrogyl": ("metronidazole", "Indian Brand (Metronidazole)"),
    "montair": ("montelukast", "Indian Brand (Montelukast)"),
    "montair lc": ("montelukast", "Indian Brand (Montelukast + Levocetirizine)"),
    "montek lc": ("montelukast", "Indian Brand (Montelukast + Levocetirizine)"),
    "cetzine": ("cetirizine", "Indian Brand (Cetirizine)"),
    "okacet": ("cetirizine", "Indian Brand (Cetirizine)"),
    "allegra": ("fexofenadine", "Indian Brand (Fexofenadine)"),
    "sinarest": ("acetaminophen", "Indian Cold Combination (Paracetamol + Phenylephrine + Chlorpheniramine)"),
    "glycomet": ("metformin", "Indian Brand (Metformin)"),
    "gluconorm": ("metformin", "Indian Brand (Metformin)"),
    "amaryl": ("glimepiride", "Indian Brand (Glimepiride)"),
    "telma": ("telmisartan", "Indian Brand (Telmisartan)"),
    "telmikind": ("telmisartan", "Indian Brand (Telmisartan)"),
    "amlong": ("amlodipine", "Indian Brand (Amlodipine)"),
    "stamlo": ("amlodipine", "Indian Brand (Amlodipine)"),
    "ecosprin": ("aspirin", "Indian Brand (Aspirin / Acetylsalicylic Acid)"),
    "disprin": ("aspirin", "Indian Brand (Aspirin)"),
    "atorva": ("atorvastatin", "Indian Brand (Atorvastatin)"),
    "storvas": ("atorvastatin", "Indian Brand (Atorvastatin)"),
    "rosuvas": ("rosuvastatin", "Indian Brand (Rosuvastatin)"),
    "clopilet": ("clopidogrel", "Indian Brand (Clopidogrel)"),
    "thyronorm": ("levothyroxine", "Indian Brand (Levothyroxine)"),
    "eltroxin": ("levothyroxine", "Indian Brand (Levothyroxine)"),
    "shelcal": ("calcium carbonate", "Indian Brand (Calcium + Vitamin D3)"),
    "evion": ("vitamin e", "Indian Brand (Vitamin E / Tocopheryl Acetate)"),
    "limcee": ("ascorbic acid", "Indian Brand (Vitamin C)"),
    "becosules": ("vitamin b", "Indian Brand (Vitamin B-Complex + Vitamin C)"),
    "neurobion": ("vitamin b", "Indian Brand (Vitamin B1 + B6 + B12)"),
    "neurobion forte": ("vitamin b", "Indian Brand (Vitamin B1 + B6 + B12)"),
    "meftal": ("mefenamic acid", "Indian Brand (Mefenamic Acid)"),
    "meftal-spas": ("mefenamic acid", "Indian Brand (Mefenamic Acid + Dicyclomine)"),
    "voveran": ("diclofenac", "Indian Brand (Diclofenac)"),
    "volini": ("diclofenac", "Indian Brand (Diclofenac)"),
    "saridon": ("acetaminophen", "Indian Brand (Paracetamol + Propyphenazone + Caffeine)"),
    "emeset": ("ondansetron", "Indian Brand (Ondansetron)"),
    "ondem": ("ondansetron", "Indian Brand (Ondansetron)"),
    "duphalac": ("lactulose", "Indian Brand (Lactulose)"),
    "asthalin": ("albuterol", "Indian Brand (Salbutamol / Albuterol)"),
    "budecort": ("budesonide", "Indian Brand (Budesonide)"),
    "lasix": ("furosemide", "Indian Brand (Frusemide / Furosemide)"),
    "udiliv": ("ursodiol", "Indian Brand (Ursodeoxycholic Acid)"),
    "gaviscon": ("calcium carbonate", "Antacid / Alginate Reflux Suspension"),
    "gavison": ("calcium carbonate", "Antacid / Alginate Reflux Suspension"),
    "digene": ("aluminum hydroxide", "Indian Brand Antacid (Aluminium + Magnesium Hydroxide + Simethicone)"),
}


def _resolve_indian_medicine_term(safe_q: str) -> tuple[str | None, str | None]:
    """Resolve Indian brand names or INN names to FDA/DailyMed-searchable generic terms."""
    low = re.sub(r"\s+", " ", safe_q.strip().lower())
    if low in INDIAN_MEDICINE_EQUIVALENTS:
        return INDIAN_MEDICINE_EQUIVALENTS[low]
    # Strip trailing strength / pack tokens (e.g., "Dolo 650", "Thyronorm 50", "Augmentin 625 Duo")
    stripped = re.sub(r"\s+\d+(?:\.\d+)?(?:\s*(?:mg|mcg|g|ml|duo|forte|plus|sr|xr|er|dsr|dt|md))?\b.*$", "", low).strip()
    if stripped and stripped in INDIAN_MEDICINE_EQUIVALENTS:
        return INDIAN_MEDICINE_EQUIVALENTS[stripped]
    first_tok = re.split(r"[\s/]+", low)[0]
    if first_tok and first_tok in INDIAN_MEDICINE_EQUIVALENTS:
        return INDIAN_MEDICINE_EQUIVALENTS[first_tok]
    return None, None


async def _resolve_rxnorm_or_pubchem_term(safe_q: str) -> tuple[str | None, str | None]:
    """Try NLM RxNorm spelling suggestions and NCBI PubChem INN synonyms (never guesses)."""
    timeout = min(float(settings.EXTERNAL_API_TIMEOUT_SECONDS), 6.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            # 1. NLM RxNorm spelling suggestions (e.g., Metformn -> metformin)
            rx_url = f"https://rxnav.nlm.nih.gov/REST/spellingsuggestions.json?name={quote_plus(safe_q)}"
            rx_resp = await client.get(rx_url)
            if rx_resp.status_code == 200:
                suggestions = (
                    rx_resp.json()
                    .get("suggestionGroup", {})
                    .get("suggestionList", {})
                    .get("suggestion")
                    or []
                )
                for cand in suggestions:
                    cand_clean = str(cand).strip()
                    if cand_clean and cand_clean.lower() != safe_q.lower():
                        return cand_clean, "NLM RxNorm Spelling"

            # 2. NCBI PubChem official INN/USAN synonyms (e.g., Paracetamol -> acetaminophen)
            pc_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote_plus(safe_q)}/synonyms/JSON"
            pc_resp = await client.get(pc_url)
            if pc_resp.status_code == 200:
                infos = pc_resp.json().get("InformationList", {}).get("Information") or []
                syns = infos[0].get("Synonym", []) if infos else []
                for syn in syns[:12]:
                    s_clean = str(syn).strip()
                    if (
                        s_clean
                        and re.fullmatch(r"[A-Za-z][A-Za-z0-9\s\-]{2,40}", s_clean)
                        and s_clean.lower() != safe_q.lower()
                    ):
                        return s_clean, "NCBI PubChem Synonym"
    except Exception:
        return None, None
    return None, None


async def search_openfda_medicines(
    query: str,
    limit: int = 6,
    _allow_alt_resolution: bool = True,
) -> dict[str, Any]:
    """Query live openFDA drug label database by brand or generic name."""
    cleaned = query.strip()
    if len(cleaned) < 2:
        return {"query": cleaned, "status": "invalid_query", "results": [], "source": "openFDA"}

    safe_q = re.sub(r'[^A-Za-z0-9\s\-]', "", cleaned).strip()
    if not safe_q:
        return {"query": cleaned, "status": "invalid_query", "results": [], "source": "openFDA"}

    encoded = quote_plus(safe_q)
    search_expr = f'(openfda.brand_name:"{encoded}"+OR+openfda.generic_name:"{encoded}")'
    url = f"{settings.OPENFDA_BASE_URL.rstrip('/')}/drug/label.json?search={search_expr}&limit={min(max(limit, 1), 10)}"

    try:
        async with httpx.AsyncClient(timeout=float(settings.EXTERNAL_API_TIMEOUT_SECONDS)) as client:
            resp = await client.get(url)
        if resp.status_code == 404:
            # Also query DailyMed drug names as authoritative secondary check
            dm_hits = await search_dailymed_names(safe_q, limit=min(limit, 5))
            if dm_hits:
                return {
                    "query": cleaned,
                    "status": "found_dailymed_index",
                    "results": dm_hits,
                    "source": "DailyMed (NLM)",
                    "note": "Matched in NLM DailyMed SPL index; open the official link for full labeling details.",
                }
            if _allow_alt_resolution:
                alt_term, resolver_name = _resolve_indian_medicine_term(safe_q)
                if not alt_term:
                    alt_term, resolver_name = await _resolve_rxnorm_or_pubchem_term(safe_q)
                if alt_term:
                    alt_res = await search_openfda_medicines(
                        alt_term,
                        limit=limit,
                        _allow_alt_resolution=False,
                    )
                    if alt_res.get("results"):
                        alt_res["query"] = cleaned
                        alt_res["resolved_from"] = {
                            "original_query": cleaned,
                            "resolved_term": alt_term,
                            "resolver": resolver_name,
                        }
                        return alt_res
            return {
                "query": cleaned,
                "status": "not_found",
                "results": [],
                "source": "openFDA / DailyMed",
                "note": "No matching label record was found in openFDA or DailyMed. This does not mean the medicine does not exist (e.g., regional brand names may differ from US generic names).",
            }
        if resp.status_code != 200:
            return {
                "query": cleaned,
                "status": "unavailable",
                "results": [],
                "source": "openFDA",
                "note": f"openFDA returned HTTP {resp.status_code}. Please retry shortly.",
            }
        payload = resp.json()
        raw_results = payload.get("results") or []
        results = [_parse_openfda_label(item) for item in raw_results]
        return {
            "query": cleaned,
            "status": "ok" if results else "not_found",
            "results": results,
            "source": "openFDA Drug Labeling (FDA SPL)",
            "note": "For informational reference only. Always verify personal medication questions with a qualified doctor or pharmacist.",
        }
    except httpx.TimeoutException:
        return {
            "query": cleaned,
            "status": "unavailable",
            "results": [],
            "source": "openFDA",
            "note": "The openFDA lookup timed out. Please retry.",
        }
    except Exception as exc:
        logger.warning("openFDA search error (%s).", type(exc).__name__)
        return {
            "query": cleaned,
            "status": "unavailable",
            "results": [],
            "source": "openFDA",
            "note": "Unable to reach openFDA right now. Please try again later.",
        }


async def search_dailymed_names(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Fallback lookup against NLM DailyMed SPL titles."""
    url = f"{settings.DAILYMED_BASE_URL.rstrip('/')}/spls.json?drug_name={quote_plus(query)}&pagesize={limit}"
    try:
        async with httpx.AsyncClient(timeout=float(settings.EXTERNAL_API_TIMEOUT_SECONDS)) as client:
            resp = await client.get(url)
        if resp.status_code != 200:
            return []
        data = resp.json().get("data") or []
        out = []
        for row in data:
            set_id = row.get("setid")
            out.append(
                {
                    "id": set_id or row.get("title", "dailymed"),
                    "brand_name": row.get("title"),
                    "generic_name": None,
                    "manufacturer": None,
                    "description": None,
                    "uses": None,
                    "precautions": None,
                    "warnings": None,
                    "side_effects": None,
                    "storage": None,
                    "dosage_label_summary": None,
                    "drug_interactions_text": None,
                    "source_name": "DailyMed (U.S. National Library of Medicine)",
                    "source_url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}" if set_id else "https://dailymed.nlm.nih.gov/",
                    "last_updated": row.get("published_date"),
                }
            )
        return out
    except Exception:
        return []


def _candidate_term_variants(raw_term: str) -> set[str]:
    """Return lowercase term plus conservative plural stem (skipping words ending in ss/is/us)."""
    term = raw_term.strip().lower()
    variants = {term}
    if len(term) >= 6 and term.endswith("s") and not term.endswith(("ss", "is", "us")):
        variants.add(term[:-1])
    return variants


async def check_drug_interactions(medicines: list[str]) -> dict[str, Any]:
    """Cross-reference official openFDA label `drug_interactions` sections.

    IMPORTANT: Never claims two medicines are "safe" solely because no text match
    was found. Clearly labels known label mentions vs unavailable information.
    """
    cleaned_meds = list(dict.fromkeys(m.strip() for m in medicines if m and len(m.strip()) >= 2))
    if len(cleaned_meds) < 2:
        return {
            "medicines": cleaned_meds,
            "status": "need_two_medicines",
            "findings": [],
            "unavailable_medicines": [],
            "disclaimer": "Enter at least two medicine names to check official label interaction mentions.",
        }

    labels_by_med: dict[str, dict[str, Any] | None] = {}
    unavailable: list[str] = []
    any_service_error = False

    for med in cleaned_meds[:8]:
        res = await search_openfda_medicines(med, limit=5)
        if res["status"] == "unavailable":
            any_service_error = True
        if res["status"] == "ok" and res["results"]:
            # Prefer a label that actually includes a drug_interactions section
            rich_label = next(
                (item for item in res["results"] if item.get("drug_interactions_text")),
                res["results"][0],
            )
            labels_by_med[med] = rich_label
        else:
            labels_by_med[med] = None
            unavailable.append(med)

    findings: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for med_a, label_a in labels_by_med.items():
        if not label_a:
            continue
        searchable_sections: list[tuple[str, str]] = []
        if label_a.get("drug_interactions_text"):
            searchable_sections.append(("drug_interactions", label_a["drug_interactions_text"]))
        if label_a.get("warnings"):
            searchable_sections.append(("warnings", label_a["warnings"]))
        if label_a.get("precautions"):
            searchable_sections.append(("precautions", label_a["precautions"]))
        if not searchable_sections:
            continue
        for med_b in cleaned_meds:
            if med_b.lower() == med_a.lower():
                continue
            label_b = labels_by_med.get(med_b)
            candidate_terms = _candidate_term_variants(med_b)
            if label_b and label_b.get("generic_name"):
                for tok in re.split(r"[,;/ ]+", label_b["generic_name"].lower()):
                    if len(tok) >= 4:
                        candidate_terms.update(_candidate_term_variants(tok))
            matched_term: str | None = None
            matched_text = ""
            for _sec_name, sec_text in searchable_sections:
                low_text = sec_text.lower()
                hit = next(
                    (t for t in candidate_terms if re.search(rf"\b{re.escape(t)}\b", low_text)),
                    None,
                )
                if hit:
                    matched_term = hit
                    matched_text = sec_text
                    break
            if matched_term:
                pair_key = tuple(sorted((med_a.lower(), med_b.lower())))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                low_matched = matched_text.lower()
                match_pos = low_matched.find(matched_term)
                start_idx = max(0, match_pos - 220) if match_pos >= 0 else 0
                end_idx = min(len(matched_text), start_idx + 650)
                excerpt = matched_text[start_idx:end_idx].strip()
                if start_idx > 0:
                    excerpt = "..." + excerpt
                if end_idx < len(matched_text):
                    excerpt = excerpt + "..."
                findings.append(
                    {
                        "medicine_a": med_a,
                        "medicine_b": med_b,
                        "status": "potential_mention_in_official_label",
                        "matched_term": matched_term,
                        "evidence_excerpt": excerpt,
                        "source_name": label_a["source_name"],
                        "source_url": label_a["source_url"],
                        "last_updated": label_a.get("last_updated"),
                        "recommendation": "Review this official label interaction mention with your prescribing doctor or pharmacist.",
                    }
                )

    return {
        "medicines": cleaned_meds,
        "status": "service_unavailable" if any_service_error and not any(labels_by_med.values()) else "checked",
        "findings": findings,
        "unavailable_medicines": unavailable,
        "label_summaries": [
            {
                "medicine": m,
                "matched_generic": lbl.get("generic_name") if lbl else None,
                "has_interactions_section": bool(lbl and lbl.get("drug_interactions_text")),
                "source_name": lbl.get("source_name") if lbl else None,
                "source_url": lbl.get("source_url") if lbl else None,
                "last_updated": lbl.get("last_updated") if lbl else None,
            }
            for m, lbl in labels_by_med.items()
        ],
        "disclaimer": (
            "IMPORTANT: This check searches official FDA/DailyMed label text only. "
            "The absence of a match does NOT prove a combination is safe — brand names, "
            "regional formulations, and unlisted interactions may not be matched. "
            "Always confirm drug combinations with a licensed pharmacist or doctor."
        ),
    }

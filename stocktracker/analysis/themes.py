"""Themes found by keyword. Edit this list to add or tune themes (then rebuild topics).

Each theme is a label and a pattern, matched case-insensitively. Patterns are kept
specific: a theme should be what a tweet is *about*, not a word that appears by chance.
"""
from __future__ import annotations

import re

THEME_PATTERNS: dict[str, str] = {
    "Defence": r"defen[cs]e|\bhal\b|\bbel\b|bharat dynamics|mazagon|cochin shipyard|\bdrdo\b|missile|ammunition",
    "Railways": r"railways?|\brvnl\b|\birfc\b|\bircon\b|\brail vikas|wagon|vande bharat",
    "PSU / PSU banks": r"\bpsus?\b|\bpsu banks?\b|public sector",
    "Banking": r"\bbank(s|ing)?\b|\bnbfc\b|\bnpas?\b|\bcasa\b|net interest margin|\bnim\b",
    "IT services": r"\bit (stocks?|sector|services|companies)|software services|\btcs\b|infosys|\bwipro\b|\bhcl ?tech",
    "AI / semiconductors": r"\bai\b|artificial intelligence|semiconductors?|\bchips?\b|data cent(er|re)s?",
    "Pharma / healthcare": r"pharma|healthcare|hospitals?|\bcdmo\b|\busfda\b",
    "Electric vehicles": r"\bevs?\b|electric vehicles?|lithium|battery|charging stations?",
    "Auto": r"\bautos?\b|automobile|two[- ]wheelers?|\bpassenger vehicles?\b|tractors?",
    "Renewables / power": r"renewables?|solar|\bwind\b|green (energy|hydrogen)|\bpower (sector|stocks?|demand)|transmission|\bthermal\b",
    "Oil & gas": r"oil (and|&) gas|\bcrude\b|\bpetro|refiner(y|ies)|\blng\b|\bcgd\b",
    "Metals & mining": r"\bmetals?\b|steel|aluminium|copper|\bzinc\b|\bmining\b|iron ore",
    "Real estate": r"real estate|realty|housing|\bproperty\b|\breits?\b",
    "Infrastructure / capex": r"infra(structure)?\b|capex|capital expenditure|\broads?\b|highways?|\bcement\b|construction",
    "FMCG / consumption": r"\bfmcg\b|consumption|consumer (stocks?|demand)|\brural\b|retail",
    "Chemicals": r"chemicals?|specialty chem|agrochem",
    "Textiles / exports": r"textiles?|garments?|exporters?|\bexports?\b|tariffs?",
    "Capital markets": r"capital markets?|\bbrokers?\b|\bamc\b|\bexchanges?\b|depositor(y|ies)|\bmcx\b|\bbse\b",
    "Insurance": r"insurance|\blic\b|\binsurers?\b",
    "Telecom": r"telecom|\b5g\b|\barpu\b|tariff hike",
    "Smallcap / midcap": r"small ?caps?|mid ?caps?|micro ?caps?",
    "IPO / listings": r"\bipos?\b|\bgmp\b|listing gains?|\bsme ipo",
    "Results / earnings": r"\bresults?\b|\bq[1-4] ?(fy)?\d*\b|earnings|\bebitda\b|\bpat\b",
    "Order wins": r"order (win|book|inflow)|bags? (an? )?order|\bwins? (an? )?order|\bcontracts?\b",
    "Dividends / buybacks": r"dividends?|buy-?backs?|bonus (issue|shares)|stock split",
    "Macro / policy": r"\brbi\b|\bfed\b|inflation|interest rates?|\bgdp\b|budget|\bfiis?\b|\bdiis?\b|\bfpis?\b",
}

THEMES: dict[str, re.Pattern] = {label: re.compile(p, re.I) for label, p in THEME_PATTERNS.items()}


def find_themes(text: str, min_hits: int = 1) -> list[str]:
    """Themes whose keywords appear at least `min_hits` times (a long text needs more than one)."""
    if min_hits <= 1:
        return [label for label, pattern in THEMES.items() if pattern.search(text)]
    return [label for label, pattern in THEMES.items() if len(pattern.findall(text)) >= min_hits]

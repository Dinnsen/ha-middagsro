"""Invented recipe pages, built the way the three sites build theirs (no text is theirs)."""

from __future__ import annotations

import json
from typing import Any

VALDEMARSRO = "https://www.valdemarsro.dk"
MADENSVERDEN = "https://madensverden.dk"
DKKOGEBOGEN = "https://www.dk-kogebogen.dk"


def valdemarsro(
    name: str,
    ingredients: list[str],
    steps: list[str],
    *,
    servings: Any = "4",
    total: str = "PT40M",
    prep: str = "PT20M",
    **more: Any,
) -> str:
    """JSON-LD of its own, instructions as one text with line breaks and headings."""
    data = {
        "@context": "https://schema.org/", "@type": "Recipe", "name": name, "recipeYield": servings,
        "prepTime": prep, "totalTime": total, "recipeCategory": "Aftensmad",
        "recipeIngredient": ingredients, "recipeInstructions": "\\n".join(steps).replace("\\n", "\n"),
        "description": f"{name} til hele familien", **more,
    }  # fmt: skip
    rows = "".join(f'<li class="ingredient">{i}</li>' for i in ingredients)
    return f"""<!DOCTYPE html><html lang="da"><head><title>{name} - nem opskrift | Valdemarsro</title>
<script>window.dataLayer = [{{"a": "<h1>ikke en overskrift</h1>"}}];</script>
<script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script></head>
<body><h1 class="post-title">{name}</h1><ul>{rows}</ul><!-- reklame --></body></html>"""


def madensverden(
    name: str,
    ingredients: list[str],
    steps: list[str],
    *,
    servings: Any = None,
    prep: str = "PT10M",
    cook: str = "PT25M",
    total: str = "PT35M",
) -> str:
    """A WordPress page: JSON-LD in an @graph with the site's other objects, HowToSteps."""
    graph = [
        {"@type": "WebSite", "name": "Madens Verden", "url": MADENSVERDEN},
        {"@type": ["Article", "BlogPosting"], "headline": name},
        {
            "@type": "Recipe",
            "name": name,
            "recipeYield": servings or ["4", "4 personer"],
            "prepTime": prep,
            "cookTime": cook,
            "totalTime": total,
            "recipeIngredient": ingredients,
            "recipeInstructions": [
                {"@type": "HowToSection", "name": "Sådan gør du", "itemListElement": [
                    {"@type": "HowToStep", "text": f"<p>{s}</p>", "url": f"{MADENSVERDEN}/#{i}"}
                    for i, s in enumerate(steps)
                ]}
            ],
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.6"},
        },
    ]  # fmt: skip
    text = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    return f"""<html><head><script type="application/ld+json" class="yoast">{text}</script>
<title>{name} - opskrift - Madens Verden</title></head><body><h1>{name}</h1></body></html>"""


def dkkogebogen(
    name: str,
    ingredients: list[str],
    steps: list[str],
    *,
    servings: str = "4 Pers.",
    time: str = "",
) -> str:
    """Microdata in a table, list items nobody closed, and the method as one block."""
    rows = "".join(
        f'<tr><td><span itemprop="ingredients">{i}</span></td></tr>' for i in ingredients
    )
    method = "<br><br>\n".join(steps)
    when = f'<meta itemprop="totalTime" content="{time}">' if time else ""
    return f"""<html><head><title>{name} opskrift - DK-kogebogen</title></head><body>
<div itemscope itemtype="http://schema.org/Recipe"><h1 itemprop="name">{name}</h1>{when}
<span itemprop="author" itemscope><span itemprop="name">En bruger</span></span>
<b itemprop="recipeYield">{servings}</b><table>{rows}</table>
<div itemprop="recipeInstructions"><div class="adv"><script>var x = "<div>";</script></div>
{method}</div></div></body></html>"""

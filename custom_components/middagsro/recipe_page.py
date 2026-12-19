"""What a recipe page says, read in one pass from start to end.

A page comes from outside, so it may be anything: half of it missing, a million
open tags, texts that pretend to be something else. It is read by a scanner that
never goes back over what it has read, with a time limit it keeps itself, and in
a worker thread (``async_read``): the worst a page can do is to have no recipe.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import html
import json
import re
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.core import HomeAssistant

READ_SECONDS = 5.0
TAG_LIMIT = 30_000  # characters of one tag, with its attributes
TEXT_LIMIT = 20_000  # characters of one text (a step, a name) before it is cleaned
MAX_LINES = 200  # ingredients, steps
MAX_NODES = 5_000  # objects in a page's recipe data
MAX_OPEN = 20  # elements read at a time, one inside another


class PageTooSlowError(ValueError):
    """A page took too long to read."""


class Clock:
    """Stops the reading of a page when its time is up."""

    def __init__(self, seconds: float = READ_SECONDS) -> None:
        """Start the clock."""
        self._end = time.monotonic() + seconds
        self._ticks = 0

    def tick(self) -> None:
        """Called at every step; looks at the time now and then."""
        self._ticks += 1
        if self._ticks % 128 == 1 and time.monotonic() > self._end:
            raise PageTooSlowError("the page took too long to read")


# ------------------------------------------------------------------ texts

# Characters nobody sees: they could hide words from the reader.
_UNSEEN = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def one_line(value: Any, limit: int = 300) -> str:
    """A text from outside on one line: no line breaks, no hidden characters. So a
    recipe's name can't look like one more line of rules in what the AI is asked."""
    text = _UNSEEN.sub("", str(value if value is not None else "")[:TEXT_LIMIT])
    return " ".join(_CONTROL.sub(" ", text).split())[:limit].rstrip()


def strip_tags(text: str) -> str:
    """The text without its tags (a "<" that starts none stays)."""
    first, *rest = text[:TEXT_LIMIT].split("<")
    out = [first]
    for part in rest:
        _tag, end, after = part.partition(">")
        out.append(f" {after}" if end else f"<{part}")
    return html.unescape("".join(out)).strip()


# ------------------------------------------------------------------ the scanner

_TAG = re.compile(r"""<(/?)([a-zA-Z][a-zA-Z0-9:-]*+)((?:[^>"']++|"[^"]*+"|'[^']*+')*+)>""")
_PLAIN_TAG = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9:-]*+)([^>]*+)>")  # a quote nobody closed
_ATTRIBUTE = re.compile(r"""([a-zA-Z_:][\w:.-]*+)\s*+=\s*+(?:"([^"]*+)"|'([^']*+)'|([^\s"'>]++))""")
# Elements whose content is not text: jumped over.
_RAW = {
    name: re.compile(rf"</{name}\s*+>", re.IGNORECASE)
    for name in ("script", "style", "noscript", "svg", "template", "textarea")
}
_VOID = {"meta", "link", "img", "br", "hr", "input", "source", "wbr", "area", "base", "col"}
_BREAKS = {"p", "br", "li", "div", "tr", "ol", "ul", "section", "h1", "h2", "h3", "h4", "h5", "h6"}


@dataclass(slots=True)
class Tag:
    """A tag, and for a script the place of its content."""

    name: str
    closing: bool
    raw: str  # its attributes, as written
    start: int
    end: int
    inner: tuple[int, int] | None = None
    after: int = 0  # where the page goes on: after a script's closing tag

    def attributes(self) -> dict[str, str]:
        """Its attributes, by name in lower case."""
        return {
            m[1].lower(): html.unescape(next((v for v in m.groups()[1:] if v is not None), ""))
            for m in _ATTRIBUTE.finditer(self.raw[:TEXT_LIMIT])
        }


def scan(page: str, clock: Clock, start: int = 0, stop: int | None = None) -> Iterator[Tag]:
    """Every tag of a page, in order. Comments and scripts are jumped over."""
    end = len(page) if stop is None else stop
    unclosed: set[str] = set()  # what was looked for to the end of the page, and not there
    at = page.find("<", start, end)
    ends = -1  # the next ">"
    while at >= 0:
        clock.tick()
        if ends < at and (ends := page.find(">", at, end)) < 0:
            return  # no tag ends after this
        if "<!--" not in unclosed and page.startswith("<!--", at):
            done = page.find("-->", at + 4, end)
            if done < 0:
                unclosed.add("<!--")
            at = page.find("<", done + 3 if done >= 0 else at + 4, end)
            continue
        match = None
        if ends - at < TAG_LIMIT:
            window = min(end, at + TAG_LIMIT)
            match = _TAG.match(page, at, window) or _PLAIN_TAG.match(page, at, window)
        if match is None:
            at = page.find("<", at + 1, end)
            continue
        name = match[2].lower()
        tag = Tag(name, bool(match[1]), match[3], at, match.end(), after=match.end())
        if name in _RAW and name not in unclosed and not tag.closing and match[3][-1:] != "/":
            closes = _RAW[name].search(page, tag.end, end)
            if closes is None:
                unclosed.add(name)
            else:
                tag.inner = (tag.end, closes.start())
                tag.after = closes.end()
        yield tag
        at = page.find("<", tag.after, end)


def _lines(page: str, start: int, stop: int, clock: Clock) -> list[str]:
    """The text of a part of a page, a line for each paragraph, list item or <br>."""
    out: list[str] = []
    line: list[str] = []
    at = start
    for tag in scan(page, clock, start, stop):
        line.append(page[at : tag.start])
        at = tag.after
        if tag.name in _BREAKS:
            out.append("".join(line))
            line = []
            if len(out) > MAX_LINES * 10:
                break
        else:
            line.append(" ")
    line.append(page[at:stop])
    out.append("".join(line))
    texts = [one_line(html.unescape(text[:TEXT_LIMIT]), TEXT_LIMIT) for text in out]
    return [text for text in texts if text]


def page_text(page: str, seconds: float = READ_SECONDS) -> str:
    """A page's readable text, for the AI when it has no recipe data."""
    clock = Clock(seconds)
    out: list[str] = []
    at = size = 0
    try:
        for tag in scan(page, clock):
            text = page[at : tag.start].strip()
            if text:
                out.append(text[:TEXT_LIMIT])
                size += len(out[-1])
            at = tag.after
            if size > 60_000:
                break
        else:
            out.append(page[at : at + TEXT_LIMIT])
    except PageTooSlowError:
        pass
    text = html.unescape(" ".join(out))
    return " ".join(_CONTROL.sub(" ", _UNSEEN.sub("", text)).split())[:15000]


def page_title(page: str) -> str:
    """A recipe page's title: its heading, else og:title or <title> without the site's name."""
    clock = Clock()
    heading: int | None = None
    title: int | None = None
    other = ""
    try:
        for tag in scan(page, clock):
            if tag.name == "h1":
                if tag.closing and heading is not None:
                    if text := one_line(strip_tags(page[heading : tag.start]), 120):
                        return text
                    heading = None
                elif not tag.closing:
                    heading = tag.end
            elif tag.name == "title" and not other:
                if tag.closing and title is not None:
                    other = one_line(strip_tags(page[title : tag.start]))
                elif not tag.closing:
                    title = tag.end
            elif tag.name == "meta" and "og:title" in tag.raw:
                found = tag.attributes()
                if found.get("property", "").lower() == "og:title":
                    other = one_line(found.get("content")) or other
    except PageTooSlowError:
        pass
    return re.split(r"\s[|–-]\s", other)[0].strip()[:120]


def page_links(page: str) -> list[tuple[str, str]]:
    """The links of a page: (address, text)."""
    out: list[tuple[str, str]] = []
    at: tuple[str, int] | None = None
    try:
        for tag in scan(page, Clock()):
            if tag.name != "a":
                continue
            if at is not None:
                out.append((at[0], one_line(strip_tags(page[at[1] : tag.start]), 200)))
                at = None
            if not tag.closing and (href := tag.attributes().get("href")):
                at = (href, tag.end)
    except PageTooSlowError:
        pass
    return out


# ------------------------------------------------------------------ the recipe


def iso_minutes(value: Any) -> int:
    """ "PT1H5M" -> 65; 0 when it is not a length of time."""
    match = re.fullmatch(
        r"P(?:(\d{1,3})D)?T?(?:(\d{1,4})H)?(?:(\d{1,5})M)?(?:[\d.]{1,8}S)?",
        str(value or "").strip()[:40].upper(),
    )
    if not match:
        return 0
    days, hours, minutes = (int(g or 0) for g in match.groups())
    return days * 1440 + hours * 60 + minutes


def _nodes(data: Any, clock: Clock) -> Iterator[dict[str, Any]]:
    """All objects in JSON-LD (lists, @graph), in order."""
    queue = [data]
    count = 0
    while queue and count < MAX_NODES:
        clock.tick()
        node = queue.pop()
        count += 1
        if isinstance(node, list):
            queue += reversed(node[:MAX_NODES])
        elif isinstance(node, dict):
            yield node
            queue += [node[key] for key in ("mainEntity", "@graph") if key in node]


def _is_recipe(node: dict[str, Any]) -> bool:
    kind = node.get("@type")
    return "Recipe" in (kind if isinstance(kind, list) else [kind])


def _texts(value: Any) -> list[str]:
    """One text or a list of them, as a list."""
    values = value if isinstance(value, list) else [value]
    return [str(v) for v in values[:MAX_LINES] if isinstance(v, str | int | float)]


def _ld_steps(value: Any, clock: Clock, depth: int = 0) -> list[str]:
    """The steps of JSON-LD instructions; a section's name is the heading of its first step."""
    if isinstance(value, str):
        return (
            _lines(value, 0, len(value[:TEXT_LIMIT]), clock) if "<" in value else value.split("\n")
        )
    if depth > 5:
        return []
    out: list[str] = []
    for item in (value if isinstance(value, list) else [value])[:MAX_LINES]:
        if isinstance(item, str):
            out += _ld_steps(item, clock, depth + 1)
        elif isinstance(item, dict):
            if item.get("itemListElement"):
                steps = _ld_steps(item["itemListElement"], clock, depth + 1)
                heading = one_line(strip_tags(str(item.get("name") or "")), 80).rstrip(":")
                if steps and heading and not steps[0].lower().startswith(heading.lower()):
                    steps[0] = f"{heading}: {steps[0]}"
                out += steps
            elif text := item.get("text") or item.get("name"):
                out += _ld_steps(str(text), clock, depth + 1)
    return out


def _json_recipe(text: str, clock: Clock) -> dict[str, Any] | None:
    try:
        # strict=False: some sites have line breaks inside the texts.
        data = json.loads(text.strip(), strict=False)
    except (ValueError, RecursionError):
        return None
    for node in _nodes(data, clock):
        if not _is_recipe(node) or not node.get("name"):
            continue
        category = " ".join(
            t for key in ("recipeCategory", "suitableForDiet") for t in _texts(node.get(key))
        )
        steps = [
            one_line(strip_tags(s), 1000) for s in _ld_steps(node.get("recipeInstructions"), clock)
        ]
        lines = [
            one_line(strip_tags(i))
            for i in _texts(node.get("recipeIngredient") or node.get("ingredients"))
        ]
        return {
            "name": one_line(strip_tags(str(node["name"])), 200),
            "yield": _texts(node.get("recipeYield")),
            "total_minutes": max(
                iso_minutes(node.get("totalTime")),
                iso_minutes(node.get("prepTime")) + iso_minutes(node.get("cookTime")),
            ),
            "active_minutes": iso_minutes(node.get("prepTime")),
            "category": category.lower(),
            "ingredients": [i for i in lines if i],
            "steps": [s for s in steps if s][:MAX_LINES],
            "tip": one_line(strip_tags(" ".join(_texts(node.get("description")))), 500),
        }  # fmt: skip
    return None


_WANTED = {
    "name", "recipeingredient", "ingredients", "recipeinstructions", "recipeyield", "totaltime",
    "preptime", "cooktime", "recipecategory", "description",
}  # fmt: skip


class _Microdata:
    """The recipe in a page's microdata (itemprop attributes), picked up on the way."""

    def __init__(self, page: str, clock: Clock) -> None:
        self.page, self.clock = page, clock
        self.started = False
        self.found: dict[str, list[tuple[int, str]]] = {}
        self.open: list[list[Any]] = []  # [property, tag name, depth, start of its content]

    def _close(self, entry: list[Any], at: int) -> None:
        self.open.remove(entry)
        prop, _name, _depth, start = entry
        self._keep(prop, start, start, at)

    def _keep(self, prop: str, at: int, start: int, stop: int, value: str | None = None) -> None:
        values = self.found.setdefault(prop, [])
        if len(values) < MAX_LINES:
            values.append((at, self.page[start:stop] if value is None else value))

    def see(self, tag: Tag) -> None:
        """Take in the page's next tag."""
        if not self.started:
            self.started = (
                "itemtype" in tag.raw.lower()
                and "schema.org/recipe" in tag.raw.lower()
                and not tag.closing
            )
            if not self.started:
                return
        for entry in self.open[:]:
            if entry[1] != tag.name:
                if entry[1] == "li" and tag.closing and tag.name in ("ul", "ol") and entry[2] == 1:
                    self._close(entry, tag.start)  # the list's last, not closed either
                continue
            if tag.closing:
                entry[2] -= 1
                if entry[2] == 0:
                    self._close(entry, tag.start)
            elif tag.name == "li" and entry[0] in ("recipeingredient", "ingredients"):
                self._close(entry, tag.start)  # a list item nobody closed
            elif tag.raw[-1:] != "/":
                entry[2] += 1
        if tag.closing or "itemprop" not in tag.raw.lower():
            return
        attributes = tag.attributes()
        for prop in attributes.get("itemprop", "").lower().split()[:5]:
            if prop not in _WANTED:
                continue
            value = attributes.get("content") or attributes.get("datetime")
            if value is not None or tag.name in _VOID or tag.raw[-1:] == "/":
                self._keep(prop, tag.start, 0, 0, html.escape(value or ""))
            elif len(self.open) < MAX_OPEN:
                self.open.append([prop, tag.name, 1, tag.end])

    def _all(self, *props: str) -> list[str]:
        return [v for _, v in sorted(v for prop in props for v in self.found.get(prop, []))]

    def recipe(self, heading: str) -> dict[str, Any] | None:
        """What was found, when it is a recipe."""

        def lines(*props: str) -> list[str]:
            return [t for t in (one_line(strip_tags(v)) for v in self._all(*props)) if t]

        ingredients = lines("recipeingredient", "ingredients")
        # The page's heading is the recipe's name; the first "name" may be the site's or author's.
        name = heading or next(iter(lines("name")), "")
        if not ingredients or not name:
            return None
        steps = [
            step[:1000]
            for block in self._all("recipeinstructions")
            for step in _lines(block, 0, len(block), self.clock)
        ]
        prep, cook, total = (
            iso_minutes(next(iter(lines(p)), "")) for p in ("preptime", "cooktime", "totaltime")
        )
        return {
            "name": name[:200],
            "yield": lines("recipeyield"),
            "total_minutes": max(total, prep + cook if cook else 0),
            "active_minutes": prep,
            "category": " ".join(lines("recipecategory")).lower(),
            "ingredients": ingredients,
            "steps": steps[:MAX_LINES],
            "tip": next(iter(lines("description")), "")[:500],
        }


def parse(page: str, seconds: float = READ_SECONDS) -> dict[str, Any] | None:
    """The recipe in a page's schema.org data, as the page writes it: {name, yield,
    total_minutes, active_minutes, category, ingredients, steps, tip}; None without one."""
    clock = Clock(seconds)
    micro = _Microdata(page, clock)
    heading = ""
    heading_at: int | None = None
    empty: dict[str, Any] | None = None
    for tag in scan(page, clock):
        if tag.name == "script":
            if tag.inner and "ld+json" in tag.raw.lower():
                found = _json_recipe(page[slice(*tag.inner)], clock)
                if found is not None and found["ingredients"]:
                    return found
                empty = empty or found  # it may be told better further down
            continue
        if tag.name == "h1" and not heading:
            if tag.closing and heading_at is not None:
                heading = one_line(strip_tags(page[heading_at : tag.start]), 200)
            heading_at = None if tag.closing else tag.end
        micro.see(tag)
    return micro.recipe(heading) or empty


async def async_read[T](hass: HomeAssistant, read: Callable[[str], T], page: str) -> T:
    """Read a page in a worker thread, so a big one never holds up Home Assistant."""
    return await hass.async_add_executor_job(read, page)

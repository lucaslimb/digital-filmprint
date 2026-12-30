"""Member page parsers adapted from omkarcloud/letterboxd-scraper at 3c3a34c.

Copyright (c) 2026 Chetan Jain. See LICENSE in this package.
"""
import html as html_lib
import json
import math
import re
from datetime import datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup

SITE = "https://letterboxd.com"

_YEAR_SUFFIX_RE = re.compile(r"^(.*?)\s*\((\d{4})\)$")
_COUNT_RE = re.compile(r"([\d.,]+)\s*([KkMm]?)")
_RATED_RE = re.compile(r"rated-(?:large-)?(\d{1,2})\b")
_AVATAR_SIZE_RE = re.compile(r"-0-\d+-0-\d+-crop")
_DEFAULT_AVATAR_RE = re.compile(r"/static/img/avatar\d*|/static/img/avatar-actor|/static/img/empty")
_UID_RE = re.compile(r"(film|viewing|filmList|list):(\d+)")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def num(value):
    """int / float / numeric string ('1,234.5') -> float; bool, junk, NaN and
    infinity -> None."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        value = str(value).strip().replace(",", "")
    try:
        out = float(value)
    except (ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def to_int(value):
    """A whole number; a float or float text is truncated ('3.7' -> 3)."""
    if _is_int(value):
        return value
    out = num(value)
    return int(out) if out is not None else None


def stripped(value):
    """A string with its edges trimmed; None for '' and for non-strings."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def soup(markup):
    return BeautifulSoup(markup or "", "lxml")


def clean(node):
    """A node / string -> whitespace-collapsed text or None."""
    if node is None:
        return None
    value = node.get_text() if hasattr(node, "get_text") else str(node)
    value = " ".join(html_lib.unescape(value).replace("\xa0", " ").split())
    return value or None


def absolute(href):
    if not href:
        return None
    href = href.strip()
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return SITE + href
    return href


def count(value):
    """'1,234' -> 1234; '13.8K' -> 13800; '2.9M' -> 2900000; junk -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = _COUNT_RE.search(str(value).replace("\xa0", " "))
    if not m:
        return None
    number, suffix = m.group(1).replace(",", ""), m.group(2).lower()
    try:
        amount = float(number)
    except ValueError:
        return None
    if suffix == "k":
        amount *= 1000
    elif suffix == "m":
        amount *= 1_000_000
    return int(round(amount))


def stars(label):
    """'★★★½' -> 3.5; '½' -> 0.5; 'half-★' -> 0.5; junk -> None."""
    if not label:
        return None
    label = str(label).strip()
    if label.startswith("half"):
        return 0.5
    full = label.count("★")
    half = 0.5 if "½" in label else 0.0
    value = full + half
    return value if value else None


def rating_from_ten(value):
    """Letterboxd's internal 1-10 scale -> stars (8 -> 4.0); 0/None -> None."""
    number = to_int(value)
    return number / 2 if number else None


def rating_from_class(node):
    """A node whose class carries rated-N (or containing one) -> stars."""
    if node is None:
        return None
    classes = " ".join(node.get("class") or []) if hasattr(node, "get") else str(node)
    m = _RATED_RE.search(classes)
    if not m and hasattr(node, "select_one"):
        inner = node.select_one("[class*='rated-']")
        m = _RATED_RE.search(" ".join(inner.get("class") or [])) if inner else None
    return rating_from_ten(m.group(1)) if m else None


def svg_rating(node):
    """svg.-rating aria-label stars inside `node` -> stars."""
    if node is None:
        return None
    svg = node.select_one("svg.-rating[aria-label], .inline-rating svg[aria-label]")
    return stars(svg.get("aria-label")) if svg else None


def has_liked_icon(node):
    if node is None:
        return False
    return bool(node.select_one("svg[aria-label='Liked'], svg.inline-liked, .icon-liked"))


def iso_date(value):
    """'2019-08-09' / '2019-08-09T…' / '21 May 2019' / '14 Aug 2019' -> 'YYYY-MM-DD'."""
    if not value:
        return None
    value = str(value).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", value):
        return value[:10]
    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%A %B %d, %Y", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def name_and_year(display):
    """'Parasite (2019)' -> ('Parasite', 2019); 'Untitled' -> ('Untitled', None)."""
    display = stripped(html_lib.unescape(display or "")) or None
    if not display:
        return None, None
    m = _YEAR_SUFFIX_RE.match(display)
    if m:
        return m.group(1).strip() or display, int(m.group(2))
    return display, None


def avatar(url):
    """Member avatar -> 1000px link; the site's default silhouette -> None."""
    if not url or _DEFAULT_AVATAR_RE.search(url):
        return None
    url = absolute(url)
    if "gravatar.com" in url:
        url = re.sub(r"([?&])size=\d+", r"\1size=1000", url)
        return url
    return _AVATAR_SIZE_RE.sub("-0-1000-0-1000-crop", url)


def json_attr(node, name):
    raw = node.get(name) if node is not None else None
    if not raw:
        return {}
    try:
        value = json.loads(html_lib.unescape(raw))
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def short_link(lid):
    return f"https://boxd.it/{lid}" if lid else None


def path_segments(href):
    return [s for s in urlparse(href or "").path.split("/") if s]


def detached(node):
    """A copy of `node` (html_text mutates <br>s) — the element itself, not
    the <html><body> wrapper lxml adds."""
    if node is None:
        return None
    body = BeautifulSoup(str(node), "lxml").body
    return body.find(True) if body is not None else None


def html_text(node):
    """Rich text node -> (plain text with paragraph breaks, inner HTML)."""
    if node is None:
        return None, None
    for br in node.find_all("br"):
        br.replace_with("\n")
    paragraphs = [clean(p) for p in node.find_all("p")] or [clean(node)]
    plain = "\n\n".join(p for p in paragraphs if p) or None
    inner = "".join(str(c) for c in node.contents).strip() or None
    return plain, inner


def pages_total(doc):
    """Highest page number in a .paginate-pages block (None when absent)."""
    numbers = [to_int(clean(a)) for a in doc.select(".paginate-pages li a, .paginate-pages li span")]
    numbers = [n for n in numbers if n]
    return max(numbers) if numbers else None


def has_next(doc):
    # diary / year-filtered pages also carry a "Next Month" / next-year
    # a.next (e.g. /dave/diary/for/2024/4/) — only a /page/N/ link is a page
    return any("/page/" in (a.get("href") or "")
               for a in doc.select(".pagination a.next, .paginate-nextprev a.next"))


def poster_request(node):
    """LazyPoster component -> (uid, base link, cache key) for fetch.posters."""
    ident = json_attr(node, "data-postered-identifier")
    path = json_attr(node, "data-resolvable-poster-path")
    uid = ident.get("uid") or (path.get("postered") or {}).get("uid")
    base = path.get("posteredBaseLink") or node.get("data-item-link")
    if not path.get("hasDefaultPoster", True) and not path.get("fallback"):
        return (uid, None, None)
    return (uid, base, path.get("cacheBustingKey"))


def film_from_poster(node):
    """A LazyPoster react-component div -> film card (poster filled later)."""
    if node is None:
        return None
    ident = json_attr(node, "data-postered-identifier")
    name, year = name_and_year(node.get("data-item-full-display-name") or node.get("data-item-name"))
    slug = node.get("data-item-slug")
    link = node.get("data-item-link") or (f"/film/{slug}/" if slug else None)
    if not (name or slug):
        return None
    uid = ident.get("uid") or ""
    film_id = to_int(uid.split(":")[-1]) if uid.startswith("film:") else None
    return {
        "id": film_id,
        "slug": slug if slug and not slug.startswith("film:") else (path_segments(link)[-1] if link else None),
        "name": name,
        "year": year,
        "link": absolute(link),
        "short_link": short_link(ident.get("lid")),
        "poster": None,
        "_poster": poster_request(node),
    }


def poster_nodes(root):
    return root.select("div.react-component[data-component-class='LazyPoster']") if root else []


def film_cards(root, container_selector=None):
    """Every LazyPoster in `root` -> (film card, its container node)."""
    out = []
    for node in poster_nodes(root):
        film = film_from_poster(node)
        if film:
            container = node.find_parent(container_selector) if container_selector else node.parent
            out.append((film, container))
    return out


def grid_film(node):
    """A grid item (li.posteritem / li.griditem / .poster-container) ->
    film card + the per-item extras the grid carries."""
    poster = node.select_one("div.react-component[data-component-class='LazyPoster']")
    film = film_from_poster(poster)
    if not film:
        return None
    avg = num(node.get("data-average-rating"))
    if avg is not None:
        film["average_rating"] = avg
    owner = node.get("data-owner-rating")
    if owner is not None:
        film["owner_rating"] = rating_from_ten(owner)
    viewing = node.select_one(".poster-viewingdata")
    if viewing is not None:
        film["member_rating"] = rating_from_class(viewing.select_one(".rating"))
        film["is_liked"] = bool(viewing.select_one(".like, .icon-liked"))
    number = node.select_one(".list-number")
    if number is not None:
        film["position"] = to_int(clean(number))
    return film


def grid_films(doc, selector="li.posteritem, li.griditem"):
    items = []
    for node in doc.select(selector):
        film = grid_film(node)
        if film:
            items.append(film)
    return items


def histogram(markup_or_node):
    """A rating-histogram block -> {average, count, distribution[10]}."""
    node = soup(markup_or_node) if isinstance(markup_or_node, str) else markup_or_node
    block = node.select_one(".rating-histogram") if node is not None else None
    if block is None:
        return None
    bins = []
    for i, row in enumerate(block.select("tr.column")):
        a = row.select_one("a[title]")
        title = html_lib.unescape(a.get("title")) if a is not None else ""
        m = re.match(r"\s*([\d,]+)\s", title)
        pct = re.search(r"\((\d+)%\)", title)
        bins.append({"rating": (i + 1) / 2, "count": count(m.group(1)) if m else 0,
                     "percent": to_int(pct.group(1)) if pct else None})
    avg_node = block.select_one(".averagerating")
    avg = total = None
    if avg_node is not None:
        title = html_lib.unescape(avg_node.get("title") or "")
        m = re.search(r"average of ([\d.]+) based on ([\d,]+)", title)
        if m:
            avg, total = num(m.group(1)), count(m.group(2))
        else:
            avg = num(clean(avg_node))
    if total is None and bins:
        total = sum(b["count"] or 0 for b in bins)
    if avg is None and bins:
        weighted = sum((b["count"] or 0) for b in bins)
        if weighted:
            avg = round(sum(b["rating"] * (b["count"] or 0) for b in bins) / weighted, 2)
    return {"average": avg, "count": total, "distribution": bins}


def badge(node):
    b = node.select_one(".badge") if node is not None else None
    if b is None:
        return None
    for cls in b.get("class") or []:
        if cls.startswith("-") and cls not in ("-small", "-large"):
            return cls[1:]
    return (clean(b) or "").lower() or None


def member_from_link(a, name=None, img=None):
    """An <a href="/<username>/"> (+ avatar img) -> member card."""
    if a is None:
        return None
    segs = path_segments(a.get("href"))
    if not segs:
        return None
    username = segs[0]
    img = img if img is not None else a.select_one("img")
    return {
        "username": username,
        "name": name or (clean(img.get("alt")) if img is not None else None) or clean(a) or username,
        "link": f"{SITE}/{username}/",
        "avatar": avatar(img.get("src")) if img is not None else None,
    }


def profile(doc, username):
    """/<member>/ -> profile."""
    header = doc.select_one(".profile-header") or doc
    name = clean(header.select_one(".person-display-name .displayname .label, .person-display-name .displayname"))
    img = header.select_one(".profile-avatar img")
    stats = {}
    for h4 in header.select(".profile-statistic"):
        label = (clean(h4.select_one(".definition")) or "").lower()
        value = count(clean(h4.select_one(".value")))
        key = {"films": "films", "this year": "films_this_year", "lists": "lists",
               "following": "following", "followers": "followers"}.get(label)
        if key:
            stats[key] = value
    location = website = None
    socials = []
    for item in header.select(".profile-metadata .metadatum"):
        href = item.get("href")
        label = clean(item)
        if not href:
            location = label
            continue
        host = (urlparse(href).hostname or "").lower()
        network = next((n for n in ("twitter", "x.com", "instagram", "bsky", "tiktok", "youtube", "facebook",
                                    "threads", "mastodon", "letterboxd") if n in host), None)
        if network:
            socials.append({"network": "twitter" if network == "x.com" else network, "link": href})
        else:
            website = href
    bio_node = doc.select_one(".profile-person-bio .collapsible-text, .profile-person-bio .body-text")
    bio_full = bio_node.get("data-full-text-url") if bio_node is not None and bio_node.select_one(".collapsed-text") else None
    if bio_node is not None:
        bio_node = bio_node.select_one(".collapsed-text") or bio_node
    bio_text, bio_html = html_text(detached(bio_node)) if bio_node is not None else (None, None)
    favourites = [film for film, _ in film_cards(doc.select_one("#favourites"))]
    watchlist = doc.select_one("section.watchlist-aside")
    watchlist_count = count(clean(watchlist.select_one("a.all-link"))) if watchlist is not None else None
    ratings = doc.select_one("section.ratings-histogram-chart")
    hist = histogram(ratings) if ratings is not None else None
    if hist is not None and ratings is not None:
        hist["count"] = count(clean(ratings.select_one(".section-accessories a"))) or hist["count"]
    member_id = None
    m = re.search(r"person:(\d+)", str(doc))
    if m:
        member_id = int(m.group(1))
    return {
        "id": member_id,
        "username": username,
        "name": name or username,
        "link": f"{SITE}/{username}/",
        "avatar": avatar(img.get("src")) if img is not None else None,
        "badge": badge(header.select_one(".person-display-name")),
        "bio": bio_text,
        "bio_html": bio_html,
        "location": location,
        "website": website,
        "social_links": socials,
        "stats": {
            "films": stats.get("films"),
            "films_this_year": stats.get("films_this_year"),
            "lists": stats.get("lists"),
            "following": stats.get("following"),
            "followers": stats.get("followers"),
            "watchlist": watchlist_count,
        },
        "favorite_films": favourites,
        "ratings": hist,
        "recent_activity": [f for f in (grid_film(li) for li in doc.select("#recent-activity li.griditem")) if f],
        "_bio_full_text": bio_full,
    }


def _viewing_id(node):
    for attr in ("data-object-id", "data-viewing-id"):
        m = _UID_RE.search(node.get(attr) or "") if node.get(attr) else None
        if m and m.group(1) == "viewing":
            return int(m.group(2))
        if attr == "data-viewing-id" and to_int(node.get(attr)):
            return to_int(node.get(attr))
    m = re.search(r"viewing:(\d+)", str(node))
    return int(m.group(1)) if m else None


def review_item(node, film=None):
    """article.production-viewing -> review card. `film` fills the film when
    the page is the film's own reviews list (no poster per item)."""
    if node is None:
        return None
    viewing_id = _viewing_id(node)
    context = node.select_one("a.context[href]")
    title_link = node.select_one("h2.primaryname a[href], .headline-2 a[href]")
    href = (context or title_link or {}).get("href") if (context or title_link) is not None else None
    owner_link = node.select_one("a.avatar[href]") or node.select_one("a.owner[href]")
    owner_name = clean(node.select_one(".displayname"))
    member = member_from_link(owner_link, name=owner_name)
    if member is None and href:
        segs = path_segments(href)
        member = {"username": segs[0], "name": owner_name or segs[0], "link": f"{SITE}/{segs[0]}/", "avatar": None} if segs else None
    poster = node.select_one("div.react-component[data-component-class='LazyPoster']")
    card = film_from_poster(poster) if poster is not None else None
    if card is None and film is not None:
        card = dict(film)
    if card is not None and href:
        segs = path_segments(href)
        if len(segs) >= 3 and segs[1] == "film" and not card.get("slug"):
            card["slug"] = segs[2]
    date_node = node.select_one("time[datetime]")
    context_text = (clean(context) or "").lower()
    body = node.select_one(".js-review-body")
    truncated = body is not None and body.select_one(".collapsed-text") is not None
    review_text, review_html = html_text(detached(body)) if body is not None else (None, None)
    likes = node.select_one(".like-link-target[data-count]")
    comments = node.select_one("a.metadata[href*='#comments'] .label")
    return {
        "id": viewing_id,
        "link": absolute(href),
        "member": member,
        "film": card,
        "rating": svg_rating(node),
        "is_liked": has_liked_icon(node.select_one(".content-reactions-strip") or node),
        "is_rewatch": "rewatch" in context_text,
        "date": iso_date(date_node.get("datetime")) if date_node is not None else None,
        "date_type": ("watched" if "watch" in context_text else "reviewed" if context_text else None),
        "has_spoilers": node.select_one(".js-spoiler-container") is not None or "may contain spoilers" in (clean(node) or ""),
        "text": review_text,
        "html": review_html,
        "is_text_truncated": truncated,
        "language": body.get("lang") if body is not None else None,
        "likes_count": to_int(likes.get("data-count")) if likes is not None else None,
        "comments_count": count(clean(comments)) if comments is not None else 0,
        "_full_text": body.get("data-full-text-url") if truncated else None,
    }


def review_items(doc, film=None):
    return [r for r in (review_item(a, film) for a in doc.select("article.production-viewing")) if r]


def full_text(markup):
    """/s/full-text/viewing:<id>/ -> (text, html)."""
    doc = soup(markup)
    body = doc.body or doc
    return html_text(body)


def diary_rows(doc):
    out = []
    for row in doc.select("tr.diary-entry-row"):
        poster = row.select_one("div.react-component[data-component-class='LazyPoster']")
        film = film_from_poster(poster)
        day = row.select_one("a.daydate[href]")
        date = None
        if day is not None:
            segs = path_segments(day.get("href"))
            nums = [s for s in segs if s.isdigit()]
            if len(nums) >= 3:
                date = f"{nums[-3]}-{int(nums[-2]):02d}-{int(nums[-1]):02d}"
        link = row.select_one("h2.primaryname a[href], h3 a[href]")
        rewatch = row.select_one("td.col-rewatch")
        review = row.select_one("td.col-review")
        review_link = review.select_one("a[href]") if review is not None else None
        like = row.select_one("td.col-like")
        out.append({
            "id": to_int(row.get("data-viewing-id")),
            "date": date,
            "link": absolute(link.get("href")) if link is not None else None,
            "film": film,
            "rating": rating_from_class(row.select_one("td.col-rating .rating")),
            "is_liked": bool(like.select_one(".icon-liked")) if like is not None else False,
            "is_rewatch": rewatch is not None and "icon-status-off" not in (rewatch.get("class") or []),
            "has_review": review is not None and "icon-status-off" not in (review.get("class") or []),
            "review_link": absolute(review_link.get("href")) if review_link is not None else None,
        })
    return out

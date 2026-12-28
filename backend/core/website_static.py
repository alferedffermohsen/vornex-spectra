"""Bounded static HTML fallback when a headless browser is unavailable."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit


class PageParser(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    IGNORED = {"script", "style", "noscript", "template", "svg"}

    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.stack = []
        self.entries = []
        self.title = []
        self.headings = []
        self.paragraphs = []
        self.links = []
        self.buttons = []
        self.images = []
        self.forms = 0
        self.main = 0
        self.lang = ""
        self.meta = {}
        self.canonical = ""
        self.jsonld = []
        self.body = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.lang = attrs.get("lang", "")
        if tag == "meta":
            key = (attrs.get("name") or attrs.get("property") or "").lower()
            if key:
                self.meta.setdefault(key, []).append(attrs.get("content", ""))
        if tag == "link" and "canonical" in (attrs.get("rel") or "").lower().split():
            self.canonical = attrs.get("href", "")
        if tag == "img":
            self.images.append(attrs)
            for entry in reversed(self.stack):
                if entry["tag"] == "a":
                    entry["attrs"].setdefault("image_alt", attrs.get("alt", ""))
                    break
        if tag == "form":
            self.forms += 1
        if tag == "main" or attrs.get("role") == "main":
            self.main += 1
        if tag in self.VOID:
            return
        entry = {"tag": tag, "attrs": attrs, "text": [], "navigation": any(item["tag"] in {"nav", "header"} for item in self.stack)}
        self.stack.append(entry)
        if tag in {"title", "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "a", "button"} or attrs.get("role") == "button" or (tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json"):
            self.entries.append(entry)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                for entry in reversed(self.stack[index:]):
                    self._finish(entry)
                del self.stack[index:]
                break

    def handle_data(self, data):
        if not data or not data.strip() or any(item["tag"] in self.IGNORED and item["tag"] != "script" for item in self.stack):
            return
        for entry in self.stack:
            if entry["tag"] in self.IGNORED and entry["tag"] != "script":
                continue
            entry["text"].append(data)
        if any(item["tag"] == "body" for item in self.stack) and not any(item["tag"] in self.IGNORED for item in self.stack):
            self.body.append(data)

    def _finish(self, entry):
        if not any(item is entry for item in self.entries):
            return
        self.entries = [item for item in self.entries if item is not entry]
        tag, attrs = entry["tag"], entry["attrs"]
        text = " ".join(" ".join(entry["text"]).split())
        if tag == "title":
            self.title.append(text)
        elif re.fullmatch(r"h[1-6]", tag):
            self.headings.append((int(tag[1]), text))
        elif tag in {"p", "li"} and text:
            self.paragraphs.append(text)
        elif tag == "a" and attrs.get("href"):
            self.links.append((attrs, text, entry["navigation"]))
        elif tag == "button" or attrs.get("role") == "button":
            self.buttons.append((attrs, text))
        elif tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json":
            self.jsonld.append("".join(entry["text"]))

    def close(self):
        super().close()
        for entry in reversed(self.stack):
            self._finish(entry)
        self.stack.clear()

    def meta_value(self, key):
        return next((value for value in self.meta.get(key, []) if value), "")

    def absolute(self, value):
        try:
            url = urljoin(self.url, value)
            parts = urlsplit(url)
            return urldefrag(url)[0] if parts.scheme in {"http", "https"} and parts.hostname else ""
        except ValueError:
            return ""

    def page_data(self):
        headings = [(level, text) for level, text in self.headings if text]
        title = next((item for item in self.title if item), "")[:300]
        links = []
        missing_links = []
        navigation = []
        for attrs, text, is_navigation in self.links:
            href = self.absolute(attrs.get("href", ""))
            if href and href not in links:
                links.append(href)
            if not (text or attrs.get("aria-label") or attrs.get("title") or attrs.get("image_alt")):
                missing_links.append({"selector": "a", "href": href, "text": text, "aria_label": attrs.get("aria-label", ""), "title": attrs.get("title", "")})
            if is_navigation and text:
                navigation.append(text)
        skipped = sum(1 for previous, current in zip(headings, headings[1:]) if current[0] > previous[0] + 1)
        missing_buttons = sum(not (text or attrs.get("aria-label") or attrs.get("title")) for attrs, text in self.buttons)
        canonical = self.absolute(self.canonical) if self.canonical else ""
        og_url = self.absolute(self.meta_value("og:url")) if self.meta_value("og:url") else ""
        og_image = self.absolute(self.meta_value("og:image")) if self.meta_value("og:image") else ""
        robots = ", ".join(value for key in ("robots", "googlebot") for value in self.meta.get(key, []) if value)
        jsonld_invalid = 0
        jsonld_without_type = 0
        for item in self.jsonld:
            try:
                parsed = json.loads(item)
                def has_type(value):
                    pending = [value]
                    visited = 0
                    while pending and visited < 2000:
                        current = pending.pop()
                        visited += 1
                        if isinstance(current, dict):
                            if current.get("@type"):
                                return True
                            pending.extend(current.values())
                        elif isinstance(current, list):
                            pending.extend(current)
                    return False
                if not has_type(parsed):
                    jsonld_without_type += 1
            except (ValueError, TypeError, RecursionError):
                jsonld_invalid += 1
        summary = {
            "headings": [text[:160] for _, text in headings[:15]],
            "paragraphs": [text[:280] for text in self.paragraphs[:20]],
            "calls_to_action": [text[:100] for attrs, text, _ in self.links if text][:15],
            "navigation_labels": [text[:80] for text in navigation[:12]],
        }
        data = {
            "title": title, "description": self.meta_value("description"), "lang": self.lang,
            "viewport": self.meta_value("viewport"), "canonical": canonical or self.canonical,
            "canonical_valid": bool(canonical), "canonical_same_origin": bool(canonical) and urlsplit(canonical).netloc == urlsplit(self.url).netloc,
            "og_title": self.meta_value("og:title"), "og_description": self.meta_value("og:description"),
            "og_url": og_url or self.meta_value("og:url"), "og_url_valid": bool(og_url),
            "og_url_same_origin": bool(og_url) and urlsplit(og_url).netloc == urlsplit(self.url).netloc,
            "og_image": og_image, "og_image_present": bool(self.meta_value("og:image")), "og_image_valid": bool(og_image),
            "og_image_secure": bool(og_image) and og_image.startswith("https://"),
            "robots_directives": robots, "robots_noindex": bool(re.search(r"\bnoindex\b", robots, re.I)),
            "jsonld_count": len(self.jsonld), "jsonld_invalid_count": jsonld_invalid, "jsonld_blocks_without_type": jsonld_without_type,
            "main_landmark_count": self.main, "headings_skipped_levels": skipped,
            "h1_count": sum(level == 1 for level, _ in headings), "h1_text": next((text for level, text in headings if level == 1), ""),
            "images_total": len(self.images), "images_missing_alt": sum("alt" not in attrs for attrs in self.images),
            "buttons_missing_name": missing_buttons, "links_count": len(self.links), "links_missing_name": len(missing_links),
            "links_missing_name_items": missing_links[:20], "link_urls": links[:40], "forms_count": self.forms,
            "content_summary": summary, "inspection_mode": "static_html", "visual_review_available": False,
        }
        return data, " ".join(self.body)[:12000]

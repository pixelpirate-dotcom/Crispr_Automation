"""Converts a browser-saved .mhtml page snapshot (Chrome's "Save As ->
Webpage, Single File") into a PDF. .mhtml is a standard MIME multipart
archive (same format as a saved email with attachments) bundling the
rendered HTML plus every referenced resource (CSS, images, fonts) — parsed
with Python's built-in email module, no exotic dependency needed for that
part. The reconstructed HTML is then rendered to PDF with WeasyPrint.

Since the .mhtml snapshot captures the page's DOM *after* the browser
already rendered it (including anything added by JavaScript), no live
network access or script execution is needed to reproduce the visible
content — it's already static at this point.
"""
import base64
import email
import re
from email import policy

import weasyprint
from bs4 import BeautifulSoup

# The site's own print-scoped container — confirmed (against a real IDT
# OligoAnalyzer .mhtml) to hold the actual results (#OAResults) while
# excluding the top nav/header (#header-container), which isn't wrapped in
# a semantic <header> tag and so can't be reliably targeted by tag name.
# Falls back to <body> if a page doesn't define this (so other pages don't
# just fail outright), in which case STRIP_TAGS/STRIP_SELECTORS below still
# clean up the known-problematic fixed/sticky-positioned elements.
CONTENT_CONTAINER_ID = "printContent"

# Elements that use fixed/sticky positioning in the live page — WeasyPrint
# doesn't replicate that positioning, so they render stacked on top of the
# real content instead of in their own column. Still present even inside
# CONTENT_CONTAINER_ID. #rmenu (Bootstrap's "affix" = sticky-on-scroll) is
# the actual floating sidebar wrapper — it contains .sideButtons (the
# Analyze/Hairpin/etc. button stack) as just one of several children, so
# targeting the whole #rmenu also catches siblings like the "Add to Order"
# button that .sideButtons alone missed. Both kept: #rmenu for the real
# fix, .sideButtons as a defensive fallback if some page variant lacks it.
STRIP_TAGS = ("header", "footer", "nav")
STRIP_SELECTORS = ("#rmenu", ".sideButtons", "#header-container")


def _decode_part(part):
    """Returns a MIME part's content, decoding text parts as UTF-8
    explicitly rather than relying on get_content()'s charset
    auto-detection. Confirmed against a real .mhtml file: Chrome's saved
    HTML part declares no charset at all, and get_content()'s fallback
    decoding mangles valid non-ASCII UTF-8 bytes (e.g. the degree/micro
    signs, both present and well-formed at the byte level) into U+FFFD
    replacement characters — the data was never actually corrupted, only
    mis-decoded by us.
    """
    payload = part.get_payload(decode=True)
    if payload is None:
        return part.get_content()
    if part.get_content_maintype() != "text":
        return payload
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError:
        charset = part.get_content_charset() or "latin-1"
        return payload.decode(charset, errors="replace")


def parse_mhtml_to_soup(mhtml_bytes: bytes) -> BeautifulSoup:
    """Parses a .mhtml snapshot into a BeautifulSoup of its HTML part, with
    all cid:-referenced inline resources (stylesheets, images) resolved to
    data URIs. Shared by the PDF converter and the IDT data extractor, since
    both need this same base parsing before doing their own thing with it.
    """
    msg = email.message_from_bytes(mhtml_bytes, policy=policy.default)

    html_part = None
    resources = {}  # cid key (no "cid:"/angle brackets) -> (content-type, content)

    for part in msg.walk():
        content_type = part.get_content_type()

        # Chrome addresses most inline resources (stylesheets especially) via
        # Content-Location: cid:xxx@mhtml.blink rather than a Content-ID
        # header — both forms show up in practice, so check both.
        content_id = part.get("Content-ID")
        if content_id:
            content_id = content_id.strip("<>")
        content_location = part.get("Content-Location")
        location_cid = None
        if content_location and str(content_location).startswith("cid:"):
            location_cid = str(content_location)[len("cid:"):]

        key = content_id or location_cid

        if content_type == "text/html" and html_part is None:
            html_part = _decode_part(part)
        elif key:
            resources[key] = (content_type, _decode_part(part))

    if html_part is None:
        raise ValueError("No HTML content found in this .mhtml file")

    def replace_cid(match):
        cid = match.group(1)
        entry = resources.get(cid)
        if entry is None:
            # Fall back to a suffix match in case of any id formatting difference.
            entry = next((v for k, v in resources.items() if k.endswith(cid) or cid.endswith(k)), None)
        if entry is None:
            return match.group(0)

        content_type, content = entry
        if isinstance(content, str):
            content = content.encode("utf-8")
        b64 = base64.b64encode(content).decode()
        return f'"data:{content_type};base64,{b64}"'

    html_fixed = re.sub(r'"cid:([^"]+)"', replace_cid, html_part)

    return BeautifulSoup(html_fixed, "html.parser")


def mhtml_to_pdf_bytes(mhtml_bytes: bytes) -> bytes:
    soup = parse_mhtml_to_soup(mhtml_bytes)

    content_root = soup.find(id=CONTENT_CONTAINER_ID)

    for tag_name in STRIP_TAGS:
        for el in (content_root or soup).find_all(tag_name):
            el.decompose()
    for selector in STRIP_SELECTORS:
        for el in (content_root or soup).select(selector):
            el.decompose()

    if content_root is not None:
        # Keep the original <head> (stylesheets already resolved to data
        # URIs above) but replace <body> with just the print-scoped content,
        # so the header-container mess is dropped without losing styling.
        head = soup.find("head")
        new_doc = BeautifulSoup("<html><body></body></html>", "html.parser")
        if head is not None:
            new_doc.html.insert(0, head)
        new_doc.body.append(content_root)
        final_html = str(new_doc)
    else:
        final_html = str(soup)

    return weasyprint.HTML(string=final_html).write_pdf()

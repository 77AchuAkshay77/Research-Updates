import os
import pathlib
import re
import xml.etree.ElementTree as ET
import requests
from google import genai

FEED_URL = (
    "https://"
    + "rss.arxiv.org/atom/gr-qc+astro-ph.CO+astro-ph.HE+quant-ph+hep-th"
)
KEYWORDS = (
    "gravitational wave",
    "black hole",
    "dark energy",
    "dark matter",
    "quantum gravity",
    "entanglement",
)

seen_file = pathlib.Path("seen.txt")
seen = set(seen_file.read_text().splitlines()) if seen_file.exists() else set()

resp = requests.get(
    FEED_URL,
    headers={"User-Agent": "paper-digest-bot/1.0"},
    timeout=30,
)
resp.raise_for_status()
print(f"Fetched {len(resp.content)} bytes from {resp.url}")

root = ET.fromstring(resp.content)
entries = [
    el for el in root.iter() if el.tag.endswith("}entry") or el.tag == "entry"
]
print(f"Total entries in feed: {len(entries)}")


def get_text(entry, name):
    for el in entry:
        if (el.tag.endswith("}" + name) or el.tag == name) and el.text:
            return re.sub(r"\s+", " ", el.text).strip()
    return ""


def get_link(entry):
    for el in entry:
        if el.tag.endswith("}link") or el.tag == "link":
            href = el.attrib.get("href", "").strip()
            if href:
                return href
    return get_text(entry, "id")


fresh, new_ids = [], []
for entry in entries:
    pid = get_text(entry, "id") or get_link(entry)
    if not pid or pid in seen:
        continue
    title = get_text(entry, "title")
    abstract = get_text(entry, "summary") or get_text(entry, "content")
    haystack = f"{title} {abstract}".lower()
    if not any(kw in haystack for kw in KEYWORDS):
        continue
    fresh.append(f"Title: {title}\nLink: {get_link(entry)}\nAbstract: {abstract}")
    new_ids.append(pid)

print(f"Found {len(fresh)} matching unseen papers.")

if fresh:
    prompt = (
        "Pick the 5 most important papers below across quantum physics, "
        "gravitational waves, dark energy, dark matter, and black holes. "
        "For each, give: bold title with arXiv link, 1-sentence core result, "
        "and 1-sentence why it matters. Keep total output under 1,850 characters.\n\n"
        + "\n---\n".join(fresh[:15])
    )
    digest = (
        genai.Client(api_key=os.environ["GEMINI_KEY"])
        .models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt,
        )
        .text
        or ""
    )
    print(f"Digest length: {len(digest)} chars")
    for i in range(0, len(digest), 1900):
        hook = requests.post(
            os.environ["HOOK_URL"],
            json={"content": digest[i : i + 1900]},
            timeout=20,
        )
        hook.raise_for_status()

seen_file.write_text("\n".join(sorted(seen | set(new_ids))[-500:]))



import os
import pathlib
import xml.etree.ElementTree as ET
import requests
from google import genai

ARXIV_URL = "https://" + "export.arxiv.org/api/query"
CATS = "(cat:gr-qc OR cat:astro-ph.CO OR cat:astro-ph.HE OR cat:quant-ph OR cat:hep-th)"
TERMS = '(abs:"gravitational wave" OR abs:"black hole" OR abs:"dark energy" OR abs:"dark matter" OR abs:"quantum gravity")'
QUERY = f"{CATS} AND {TERMS}"

seen_file = pathlib.Path("seen.txt")
seen = set(seen_file.read_text().splitlines()) if seen_file.exists() else set()

resp = requests.get(
    ARXIV_URL,
    params={
        "search_query": QUERY,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": 25,
    },
    headers={"User-Agent": "paper-digest-bot/1.0"},
    timeout=30,
)
resp.raise_for_status()
print(f"Fetched {len(resp.content)} bytes from {resp.url}")

root = ET.fromstring(resp.content)
entries = [el for el in root.iter() if el.tag.endswith("}entry")]
print(f"Total entries in feed: {len(entries)}")

def child_text(entry, name):
    for el in entry:
        if el.tag.endswith("}" + name) and el.text:
            return " ".join(el.text.split())
    return ""

fresh, new_ids = [], []
for entry in entries:
    pid = child_text(entry, "id")
    if not pid or pid in seen:
        continue
    title = child_text(entry, "title")
    abstract = child_text(entry, "summary")
    fresh.append(f"Title: {title}\nLink: {pid}\nAbstract: {abstract}")
    new_ids.append(pid)

print(f"Found {len(fresh)} unseen papers.")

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


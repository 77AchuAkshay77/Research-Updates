import os
import pathlib
import xml.etree.ElementTree as ET
import requests
from google import genai

NS = {"a": "http://w3.org"}
ARXIV_URL = "https://arxiv.org"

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
    timeout=30,
)
resp.raise_for_status()

fresh, new_ids = [], []
for entry in ET.fromstring(resp.content).findall("a:entry", NS):
    pid = entry.findtext("a:id", "", NS).strip()
    if not pid or pid in seen:
        continue
    title = " ".join(entry.findtext("a:title", "", NS).split())
    abstract = " ".join(entry.findtext("a:summary", "", NS).split())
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
    digest = genai.Client(api_key=os.environ["GEMINI_KEY"]).models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
    ).text or ""
    for i in range(0, len(digest), 1900):
        hook = requests.post(
            os.environ["HOOK_URL"],
            json={"content": digest[i : i + 1900]},
            timeout=20,
        )
        hook.raise_for_status()

seen_file.write_text("\n".join(sorted(seen | set(new_ids))[-500:]))

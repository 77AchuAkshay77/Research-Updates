import datetime
import os
import pathlib
import re
import time
import xml.etree.ElementTree as ET
import requests
from google import genai
from google.genai import errors

FEED_URL = (
    "https://"
    + "rss.arxiv.org/atom/gr-qc+astro-ph.CO+astro-ph.HE+quant-ph+hep-th"
)
OPENALEX_URL = "https://" + "api.openalex.org/works"
MODELS = (
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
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
print(f"Total entries in arXiv feed: {len(entries)}")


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


def rebuild_abstract(inv_index):
  if not inv_index:
    return ""
  words = {}
  for word, positions in inv_index.items():
    for pos in positions:
      words[pos] = word
  return " ".join(words[k] for k in sorted(words))


fresh, new_ids = [], []
for entry in entries:
  pid = get_text(entry, "id") or get_link(entry)
  if not pid or pid in seen:
    continue
  title = get_text(entry, "title")
  abstract = get_text(entry, "summary") or get_text(entry, "content")
  if not any(kw in f"{title} {abstract}".lower() for kw in KEYWORDS):
    continue
  fresh.append(f"Title: {title}\nLink: {get_link(entry)}\nAbstract: {abstract}")
  new_ids.append(pid)

if not fresh:
  since = (datetime.date.today() - datetime.timedelta(days=14)).isoformat()
  oa = requests.get(
      OPENALEX_URL,
      params={
          "search": (
              '("gravitational wave" OR "black hole" OR "dark energy"'
              ' OR "dark matter" OR "quantum gravity")'
          ),
          "filter": f"from_publication_date:{since},has_abstract:true",
          "sort": "publication_date:desc",
          "per_page": 15,
      },
      headers={"User-Agent": "paper-digest-bot/1.0"},
      timeout=30,
  )
  oa.raise_for_status()
  for work in oa.json().get("results", []):
    pid = work.get("id", "")
    if not pid or pid in seen:
      continue
    title = (work.get("title") or "").strip()
    link = work.get("doi") or pid
    abstract = rebuild_abstract(work.get("abstract_inverted_index"))
    fresh.append(f"Title: {title}\nLink: {link}\nAbstract: {abstract}")
    new_ids.append(pid)
  print(f"OpenAlex fallback added {len(fresh)} unseen papers.")

print(f"Found {len(fresh)} matching unseen papers.")

if fresh:
  prompt = (
      "Pick the 5 most important papers below across quantum physics, "
      "gravitational waves, dark energy, dark matter, and black holes. "
      "For each, give: bold title with link, 1-sentence core result, "
      "and 1-sentence why it matters. Keep total output under 1,850 characters.\n\n"
      + "\n---\n".join(fresh[:15])
  )
  digest = ""
  with genai.Client(api_key=os.environ["GEMINI_KEY"]) as client:
    for model_name in MODELS:
      try:
        print(f"Trying {model_name}...")
        digest = (
            client.models.generate_content(
                model=model_name,
                contents=prompt,
            ).text
            or ""
        )
        if digest:
          break
      except errors.APIError as exc:
        print(f"{model_name} failed ({exc.code}); trying next model.")
        time.sleep(3)
  if not digest:
    raise RuntimeError("All fallback Gemini models were temporarily busy.")
  print(f"Digest length: {len(digest)} chars")
  for i in range(0, len(digest), 1900):
    hook = requests.post(
        os.environ["HOOK_URL"],
        json={"content": digest[i : i + 1900]},
        timeout=20,
    )
    hook.raise_for_status()

seen_file.write_text("\n".join(sorted(seen | set(new_ids))[-500:]))




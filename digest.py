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


def post_discord(text):
  for i in range(0, len(text), 1900):
    requests.post(
        os.environ["HOOK_URL"],
        json={"content": text[i : i + 1900]},
        timeout=20,
    ).raise_for_status()


candidates = []
for entry in entries:
  pid = get_text(entry, "id") or get_link(entry)
  if not pid or pid in seen:
    continue
  title = get_text(entry, "title")
  abstract = get_text(entry, "summary") or get_text(entry, "content")
  if not any(kw in f"{title} {abstract}".lower() for kw in KEYWORDS):
    continue
  candidates.append(
      (pid, f"Title: {title}\nLink: {get_link(entry)}\nAbstract: {abstract}")
  )

if not candidates:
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
          "per_page": 50,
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
    candidates.append(
        (pid, f"Title: {title}\nLink: {link}\nAbstract: {abstract}")
    )
  print(f"OpenAlex fallback added {len(candidates)} unseen papers.")

batch = candidates[:20]
batch_ids = [pid for pid, _ in batch]
batch_texts = [text for _, text in batch]
print(f"Found {len(candidates)} matching unseen papers; reviewing {len(batch)}.")

if batch_texts:
  prompt = (
      "Pick maximum 10 most important papers below across quantum physics, "
      "gravitational waves, dark energy, dark matter, and black holes. "
      "For each paper, specifiy which topic it is from."
      "The list is given in the order of preference from most important to least important. "
      "For each, give: bold title with link, 1-sentence core result, "
      "and 1-sentence why it matters. Separate each paper with a blank line "
      "and keep total output under 3,500 characters.\n\n"
      + "\n---\n".join(batch_texts)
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
  chunk = ""
  for block in digest.split("\n\n"):
    piece = f"{chunk}\n\n{block}" if chunk else block
    if len(piece) > 1900:
      if chunk:
        post_discord(chunk)
      chunk = block
    else:
      chunk = piece
  if chunk:
    post_discord(chunk)

seen_file.write_text("\n".join(sorted(seen | set(batch_ids))[-500:]))




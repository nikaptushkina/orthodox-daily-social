"""Change a day's texts from a comment on its pull request ("change: …").

    python3 -m social.change 2026-12-21 --file comment.txt

The comment says, in plain words, what to change ("change: slide 2 heading to Who she was",
"change: in the caption, say Great Martyr instead of Greatmartyr"). The AI set in config.json
finds the texts to change and rewrites only those; nothing else is touched.

Exact swaps work without the AI too, written with quotation marks:
    change: "Who he was" -> "Who she was"
    change: replace "Greatmartyr" with "Great Martyr"
Each swap changes that wording wherever it appears in the day's texts.

Prints one JSON line: {"changes": [{"field", "where", "before", "after"}], "reel": true/false}.
"""
import argparse
import json
import os
import re
import sys

from . import ai
from .build import ROOT, load_json

# Values that are not wording: never changed from a comment.
FIXED = {"date", "kind", "icon", "icon_credit", "accent", "mood", "style", "needs"}

SYSTEM = """You edit the texts of one day's Instagram posts for Orthodox Daily (orthodoxdaily.net), an Eastern
Orthodox Christian calendar, as the person asks. Change ONLY what the instruction asks for, in the fewest
fields; keep every other word exactly as it is. When the person gives the new wording, use it exactly.
Don't add facts of your own. Keep the tone calm, reverent and plain, with no emoji.
Answer with one JSON object only, no commentary."""

GUIDE = """Where each text appears:
- story.*: the Story image (title, subtitle, date line, commemorations, fasting, readings).
- feed.*: the feed carousel. For a saint: slide 1 has feed.name, feed.subtitle and feed.dates over the
  icon; slide 2 has feed.heading ("Who he was" / "Who she was" / "Who they were") and feed.life (the
  paragraphs); slide 3 has feed.intercession. Other carousels: go by the field names.
- feed.caption: the Instagram caption of the feed post.
- reel.*: the Reel (its screens, and reel.caption is the Reel's caption)."""


def leaves(node, path=""):
    """Every editable text in the day: (field path, text)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in FIXED:
                yield from leaves(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from leaves(v, f"{path}.{i}")
    elif isinstance(node, str) and path:
        yield path, node


def put(content, path, text):
    *parents, last = path.split(".")
    node = content
    for p in parents:
        node = node[int(p)] if isinstance(node, list) else node[p]
    if isinstance(node, list):
        node[int(last)] = text
    else:
        node[last] = text


def where(path):
    """A field path in words: 'feed.life.0' → 'carousel · life, paragraph 1'."""
    area, *rest = path.split(".")
    if path in ("feed.caption", "reel.caption"):
        return "caption" if area == "feed" else "Reel caption"
    words = []
    for r in rest:
        if r.isdigit():
            words[-1:] = [f"{words[-1] if words else ''}, {'paragraph' if words[-1:] == ['life'] else 'no.'} {int(r) + 1}"]
        else:
            words.append(r.replace("_", " "))
    return {"story": "Story", "feed": "carousel", "reel": "Reel"}.get(area, area) + " · " + " ".join(words)


QUOTE = r"[\"“”'‘’]"


def swaps(instruction):
    """Quoted swaps: "old" -> "new", "old" → "new", replace "old" with "new", "old" to "new"."""
    pat = (r'(?:replace\s+)?' + QUOTE + r'(.+?)' + QUOTE + r'\s*(?:->|→|=>|\bwith\b|\bto\b|\bby\b)\s*'
           + QUOTE + r'(.*?)' + QUOTE)
    return [(a, b) for a, b in re.findall(pat, instruction, flags=re.I | re.S) if a and a != b]


def apply_swaps(fields, pairs):
    new = dict(fields)
    for old, repl in pairs:
        hit = False
        for k, v in new.items():
            if old in v:
                new[k], hit = v.replace(old, repl), True
        if not hit:
            return None, f"“{old}” isn't in this day's texts (it must match exactly, capitals included)."
    return new, None


def ask_ai(instruction, fields):
    listing = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items())
    prompt = (f"{GUIDE}\n\nTHE DAY'S TEXTS (field: text):\n{listing}\n\nTHE PERSON ASKS:\n{instruction}\n\n"
              'Answer as JSON: {"edits": [{"field": "<field name from the list>", "text": "<the whole new text '
              'of that field>"}], "note": "<empty, or one short sentence if something asked for could not be done>"}')
    out = ai.ask_json(SYSTEM, prompt) or {}
    new, note = dict(fields), (out.get("note") or "").strip()
    for e in out.get("edits") or []:
        f, t = (e or {}).get("field"), (e or {}).get("text")
        if f in new and isinstance(t, str):
            new[f] = t
    return new, note


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date")
    ap.add_argument("--file", required=True)
    ap.add_argument("--no-ai", action="store_true")
    args = ap.parse_args()

    path = os.path.join(ROOT, "posts", args.date, "content.json")
    content = load_json(path)
    instruction = open(args.file, encoding="utf-8").read().strip()
    instruction = re.sub(r"^\s*change\s*:?\s*", "", instruction, flags=re.I).strip()
    if not instruction:
        raise SystemExit("Say what to change after `change:`.")
    fields = dict(leaves(content))

    new, note = None, ""
    pairs = swaps(instruction)
    if pairs:
        new, problem = apply_swaps(fields, pairs)
        if new is None and not (not args.no_ai and ai.available()):
            raise SystemExit(problem)
    if new is None:
        if args.no_ai or not ai.available():
            raise SystemExit('Without the AI, write the change as an exact swap: change: "old words" -> "new words"')
        try:
            new, note = ask_ai(instruction, fields)
        except Exception as e:
            raise SystemExit(f"The AI could not be used ({e}). Try again later, or write the change as an exact "
                             'swap: change: "old words" -> "new words"')

    changes = [{"field": k, "where": where(k), "before": fields[k], "after": new[k]}
               for k in fields if new[k] != fields[k]]
    if not changes:
        raise SystemExit(note or "Nothing was changed: the request didn't match any of this day's texts.")
    for c in changes:
        if c["field"].endswith("caption") and len(c["after"]) > 2200:
            raise SystemExit(f"The new {c['where']} would be {len(c['after'])} characters; Instagram allows 2,200.")
        put(content, c["field"], c["after"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(json.dumps({"changes": changes, "note": note,
                      "reel": any(c["field"].startswith("reel.") for c in changes)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

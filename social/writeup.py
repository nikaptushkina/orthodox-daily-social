"""Use a write-up the person sends on the pull request (a comment starting "write-up:").

    python3 -m social.writeup 2026-12-03 --file text.txt

Writes the saint's `life` (two paragraphs) or the feast's `meaning` (three sentences)
ONLY from that text, updates the caption, and takes "write-up" off `needs`.
With the AI from config.json, the text is condensed to fit the slides; without
it, sentences are taken word for word from the text. Prints what is still needed.
"""
import argparse
import json
import os
import re
import sys

from . import ai
from .build import ROOT, load_json
from .draft import (SYSTEM, check_caption, check_paragraphs, heading_guess, verbatim_paragraphs, words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date")
    ap.add_argument("--file", required=True)
    ap.add_argument("--no-ai", action="store_true")
    args = ap.parse_args()

    path = os.path.join(ROOT, "posts", args.date, "content.json")
    content = load_json(path)
    feed = content.get("feed") or {}
    text = open(args.file, encoding="utf-8").read().strip()
    text = re.sub(r"^\s*write-?up:\s*", "", text, flags=re.I).strip()
    if words(text) < 15:
        raise SystemExit("The write-up is too short to write from. Send a few sentences at least.")
    if feed.get("kind") == "saint":
        field, n, lo, hi, one = "life", 2, 25, 45, False
        what = "the saint's life: exactly two short paragraphs of 25–45 words each"
    elif feed.get("kind") == "feast":
        field, n, lo, hi, one = "meaning", 3, 20, 30, True
        what = "what the feast celebrates: exactly three sentences of 20–30 words each"
    else:
        raise SystemExit("This day's carousel has no saint or feast to write about.")

    new = None
    caption = feed.get("caption", "")
    if not args.no_ai and ai.available():
        check_life, check_cap = check_paragraphs(n, lo, hi), check_caption(text + "\n\n" + caption)
        errors = None
        for _ in range(2):
            prompt = (f"Write {what}, ONLY from the SOURCE below (no facts from anywhere else, not even well-known ones), "
                      f"for the carousel about {feed.get('name')}. Also rewrite the Instagram caption below so its "
                      "middle paragraphs use the SOURCE; keep its first line, its closing lines and hashtags as they are.\n"
                      f'Answer as JSON: {{"{field}": [...], "caption": "..."}}\n\n'
                      + (("Problems with your last answer:\n" + "\n".join(errors) + "\n\n") if errors else "")
                      + f"SOURCE:\n{text}\n\nCAPTION NOW:\n{caption}")
            try:
                out = ai.ask_json(SYSTEM, prompt) or {}
            except Exception as e:
                print(f"The AI could not be used ({e}); taking sentences word for word instead.")
                break
            errors = [f"- {field}: {p}" for p in check_life(out.get(field))] + \
                     [f"- caption: {p}" for p in check_cap(out.get("caption"))]
            if not errors:
                new, caption = out[field], out["caption"]
                break
    if new is None:
        new = verbatim_paragraphs(text, n, hi + 5, one_sentence=one)
        if new is None:  # keep the person's text as it is, split into n parts by sentence
            sents = [x for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
            k = max(1, -(-len(sents) // n))
            new = [" ".join(sents[i * k:(i + 1) * k]) for i in range(n)]
            new = [p for p in new if p] + [""] * (n - len([p for p in new if p]))
    feed[field] = new
    if field == "life":  # he, she or they, now that there is a write-up to tell from
        feed["heading"] = heading_guess(feed.get("name"), text)
    feed["caption"] = caption
    feed["needs"] = [x for x in feed.get("needs", []) if x != "write-up"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(json.dumps({"updated": field, "still_needed": feed["needs"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

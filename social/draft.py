"""Draft a day's posts on GitHub, following AUTOMATION.md, without Claude.

    python3 -m social.draft 2026-12-03                  # writes posts/2026-12-03/content.json
    python3 -m social.draft 2026-12-03 --out _draft     # also the pull request's title and body
    python3 -m social.draft 2026-12-03 --no-ai          # templates only, no AI

Everything that follows a rule is decided here, in code: what to post that weekday,
which saint, feast, reading or psalm, the dates, fasting, references, icons. Scripture
is never written: it is chosen by index and rendered word for word by social.build.

Only the wording (captions, the saint's life, the feast's meaning, short subtitles)
is written by the AI set in config.json "ai", and only from the day's own write-ups
and readings. Every AI text is checked before it's used: lengths, names, and every
quotation must appear word for word in the sources. A second AI pass lists anything
it can't find in the sources; that goes at the top of the pull request.
Without an AI key, plain templates are used and the saint's or feast's text is
asked for on the pull request (comment "write-up: ...").
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

from . import ai
from .build import ROOT, clean, load_json, psalm_verses, reading_book, reading_ref, reading_verses

WRITEUP_MIN_WORDS = 60  # shorter than this, two 25–45-word paragraphs can't honestly be written from it
HASHTAGS = ["#OrthodoxChristian", "#OrthodoxChurch", "#SaintOfTheDay", "#GospelOfTheDay", "#DailyPrayer",
            "#Psalms", "#Scripture", "#OrthodoxFeasts"]
ACCENTS = ["feast", "theotokos", "martyr", "lent", "pentecost", "ordinary"]
STOP = set("""saint saints holy venerable father fathers mother mothers among martyr martyrs greatmartyr great
hieromartyr virgin bishop archbishop glorious illustrious apostle apostles prophet prophetess blessed righteous
wonderworker monk nun abbot abbess metropolitan patriarch first called godbearing equal right believing
synaxis repose leavetaking forefeast afterfeast memorial also with from that this their most into""".split())

EPISTLES = {  # book name -> (book_intro, book_title, how the reading is announced)
    "Acts": ("The Acts of the", "Apostles", "The reading from the Acts of the Apostles."),
    "Romans": ("The Epistle of St Paul to the", "Romans", None),
    "1 Corinthians": ("The First Epistle of St Paul to the", "Corinthians", None),
    "2 Corinthians": ("The Second Epistle of St Paul to the", "Corinthians", None),
    "Galatians": ("The Epistle of St Paul to the", "Galatians", None),
    "Ephesians": ("The Epistle of St Paul to the", "Ephesians", None),
    "Philippians": ("The Epistle of St Paul to the", "Philippians", None),
    "Colossians": ("The Epistle of St Paul to the", "Colossians", None),
    "1 Thessalonians": ("The First Epistle of St Paul to the", "Thessalonians", None),
    "2 Thessalonians": ("The Second Epistle of St Paul to the", "Thessalonians", None),
    "1 Timothy": ("The First Epistle of St Paul to", "Timothy", None),
    "2 Timothy": ("The Second Epistle of St Paul to", "Timothy", None),
    "Titus": ("The Epistle of St Paul to", "Titus", None),
    "Philemon": ("The Epistle of St Paul to", "Philemon", None),
    "Hebrews": ("The Epistle of St Paul to the", "Hebrews", None),
    "James": ("The Catholic Epistle of", "St James", "The reading from the Catholic Epistle of Saint James."),
    "1 Peter": ("The First Catholic Epistle of", "St Peter", "The reading from the First Catholic Epistle of Saint Peter."),
    "2 Peter": ("The Second Catholic Epistle of", "St Peter", "The reading from the Second Catholic Epistle of Saint Peter."),
    "1 John": ("The First Catholic Epistle of", "St John", "The reading from the First Catholic Epistle of Saint John."),
    "2 John": ("The Second Catholic Epistle of", "St John", "The reading from the Second Catholic Epistle of Saint John."),
    "3 John": ("The Third Catholic Epistle of", "St John", "The reading from the Third Catholic Epistle of Saint John."),
    "Jude": ("The Catholic Epistle of", "St Jude", "The reading from the Catholic Epistle of Saint Jude."),
}
GOSPELS = {"Matthew", "Mark", "Luke", "John"}
LABELS = {"Departed": "For the departed", "Theotokos": "For the Theotokos", "Entrance": "For the Entry"}


# ---------------------------------------------------------------- small helpers

def D(s):
    return dt.date.fromisoformat(s) if isinstance(s, str) else s


def md(d):          # "December 3"
    return f"{d:%B} {d.day}"


def wmd(d):         # "Thursday, December 3"
    return f"{d:%A}, {d:%B} {d.day}"


def short_md(d):    # "Dec 3"
    return f"{d:%b} {d.day}"


def old_calendar(d):
    """The civil date on which the Old (Julian) Calendar keeps the same day (1900–2099)."""
    return d + dt.timedelta(days=13)


def words(text):
    return len(re.findall(r"[\w’'-]+", text or ""))


def day_file(d):
    p = os.path.join(ROOT, "days", f"{D(d).isoformat()}.json")
    return load_json(p) if os.path.exists(p) else None


def tokens(name):
    return {w for w in re.findall(r"[a-z]+", (name or "").lower().replace("-", " ")) if len(w) >= 4 and w not in STOP}


def plain_name(name):
    """'Our Venerable Father John the Silent, Bishop of Colonia (558)' -> without the year."""
    name = re.sub(r"\s*\([^)]*\d[^)]*\)", "", name or "").strip()
    return re.sub(r"\s+", " ", name).strip(" .;")


def story_text(s):
    return clean(s.get("story") or "")


def match_story(day, name, exclude_generic=True):
    """The write-up in day['stories'] about this saint or feast (best word overlap), or None."""
    want = tokens(name)
    best, score = None, 0
    for s in day.get("stories") or []:
        n = len(want & tokens(s.get("title")))
        if n > score:
            best, score = s, n
    return best


def segments(day):
    segs = [plain_name(s) for s in (day.get("summary_title") or "").split(";") if s.strip()]
    return segs or [plain_name(s) for s in day.get("saints") or []]


def fasting(day):
    """('Fish allowed', 'fish') from the day's fast level and exception."""
    level = day.get("fast_level") or 0
    exc = (day.get("fast_exception_desc") or "").lower()
    if level == 0:
        return "No fast", "none"
    if "fish" in exc:
        return "Fish allowed", "fish"
    if any(w in exc for w in ("dairy", "cheese", "eggs", "milk")):
        return "Dairy allowed", "dairy"
    if "wine" in exc or "oil" in exc:
        return "Wine and oil allowed", "fast"
    if level == 1:
        return "Fast day", "fast"
    return "Strict fast", "fast"


def fast_name(day):
    """'Nativity Fast' when the day is in one of the long fasts, else ''."""
    desc = day.get("fast_level_desc") or ""
    return desc if (day.get("fast_level") or 0) > 1 and "Fast" in desc else ""


def fasting_sentence(day):
    """The feast's 'Fasting' row, only from the data."""
    text, _ = fasting(day)
    if text == "No fast":
        return "There is no fast on this day."
    exc = (day.get("fast_exception_desc") or "").strip().rstrip(".")
    within = f"Kept within the {fast_name(day)}" if fast_name(day) else "A fast day"
    return f"{within}; {exc.lower()}." if exc else f"{within}, with a strict fast."


def services_sentence(level):
    level = level or 0
    if level >= 7:
        return "One of the Twelve Great Feasts, kept with an All-night Vigil on the eve."
    if level >= 5:
        return "Kept with an All-night Vigil on the eve."
    if level == 4:
        return "Kept with a Polyeleos at Matins."
    return "Its hymns are added to the day's services."


def readings_of(day, desc=None):
    """Epistle and Gospel references, '' description = the day's own."""
    out = []
    for r in day.get("readings") or []:
        if r.get("source") in ("Epistle", "Gospel") and (desc is None or (r.get("description") or "") == desc):
            out.append(reading_ref(r))
    return out


def reading_groups(day):
    """[(description, [refs])]: the day's own ('' first), then each extra Epistle with its Gospel.
    A Gospel joins the Epistle before it even when the data spells the name differently
    ('St Sabbas' / 'St Sabas')."""
    groups = []
    for r in day.get("readings") or []:
        if r.get("source") not in ("Epistle", "Gospel"):
            continue
        desc = r.get("description") or ""
        same = next((g for g in groups if g[0] == desc), None)
        if same is None and r["source"] == "Gospel" and groups and groups[-1][0] and desc and len(groups[-1][1]) == 1:
            same = groups[-1]
        if same is None:
            same = (desc, [])
            groups.append(same)
        same[1].append(reading_ref(r))
    groups.sort(key=lambda g: g[0] != "")
    return groups


def story_readings(day):
    out = []
    groups = reading_groups(day)
    has_main = bool(groups) and groups[0][0] == ""
    for desc, refs in groups:
        if not desc or not has_main:
            label = "Readings of the day"
        else:
            label = LABELS.get(desc) or (f"For {desc}" if desc.startswith("St ") else f"For the {desc}")
        out.append({"label": label, "refs": refs})
    return out[:2]


def week_line(day):
    for t in day.get("titles") or []:
        if " week " in t or t.endswith(" week"):
            return t
    return ""


def is_feast(day):
    return bool(day and day.get("feasts"))


def is_great(day):
    return is_feast(day) and (day.get("feast_level") or 0) >= 7


def explained_before(ds, fdate, name):
    """True if an earlier post already explained this feast (it is never explained twice)."""
    for p in glob.glob(os.path.join(ROOT, "posts", "*", "content.json")):
        if os.path.basename(os.path.dirname(p)) >= ds:
            continue
        try:
            feed = load_json(p).get("feed") or {}
        except Exception:
            continue
        if feed.get("kind") == "feast" and feed.get("name") == name and feed.get("date") == wmd(fdate):
            return True
    return False


def pick_feast(start, days, ds=None):
    """Great Feasts first, then the highest feast_level, then the nearest; never one already explained."""
    cands = []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        f = day_file(d)
        if is_feast(f) and not (ds and explained_before(ds, d, f["feasts"][0])):
            cands.append((0 if is_great(f) else 1, -(f.get("feast_level") or 0), i, d, f))
    return min(cands)[3:] if cands else (None, None)


def accent_for(day, name=""):
    n = (name or "") + " " + " ".join(day.get("feasts") or [])
    if "Theotokos" in n or "Mother of God" in n:
        return "theotokos"
    if is_great(day):
        return "feast"
    if re.search(r"[Mm]artyr", name or ""):
        return "martyr"
    return "ordinary"


def ref_line(ref):
    """'Luke 17:26–37' -> 'Chapter 17, verses 26–37'."""
    m = re.match(r"^(?:[1-3] )?[A-Za-z ]+?\s+(\d+):(.+)$", ref)
    if m and ":" not in m.group(2):
        return f"Chapter {m.group(1)}, verses {m.group(2)}"
    chapters = re.findall(r"(\d+):", ref)
    return f"Chapters {chapters[0]}–{chapters[-1]}" if chapters else ref


def short_ref(ref):
    """A Reel title that fits on one line."""
    if len(ref) <= 16:
        return ref
    m = re.match(r"^(.+?\s+\d+):", ref)
    return m.group(1) if m else ref[:16]


def gospel_index(day):
    rs = day.get("readings") or []
    for want in (lambda r: r["source"] == "Gospel" and not r.get("description"),
                 lambda r: r["source"] == "Gospel",
                 lambda r: r["source"] == "Epistle" and not r.get("description"),
                 lambda r: r["source"] == "Epistle"):
        for i, r in enumerate(rs):
            if want(r):
                return i
    return None


def scripture_text(day, index):
    _, verses = reading_verses(day, index)
    return " ".join(v["t"] for v in verses)


def last_line(text, limit=150):
    """A short closing line, word for word: the last sentence of the passage that fits."""
    parts = [p.strip() for p in re.split(r"(?<=[.?!;])\s+", text) if p.strip()]
    for p in reversed(parts):
        if 20 <= len(p) <= limit:
            return p
    return parts[-1][:limit] if parts else text[:limit]


def verbatim_paragraphs(text, n, most, one_sentence=False):
    """Without AI: n paragraphs taken word for word from the write-up, each at most `most` words
    (one sentence each for a feast's meaning). None if the write-up can't fill them."""
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"‘'])", text or "") if x.strip()]
    out, cur = [], ""
    for x in sents:
        if words(x) > most:
            continue
        if one_sentence:
            out.append(x)
        elif cur and words(cur + " " + x) > most:
            out.append(cur)
            cur = x
        else:
            cur = (cur + " " + x).strip()
        if len(out) == n:
            return out
    if cur and not one_sentence:
        out.append(cur)
    return out[:n] if len(out) >= n and all(words(p) >= 12 for p in out[:n]) else None


def first_clause(text, limit=48):
    m = re.match(r"^(.{8,%d}?)[,;:.]" % limit, text)
    return (m.group(1) if m else text[:limit].rsplit(" ", 1)[0]).strip()


def icon_for(story):
    if not story:
        return None, "no write-up to find an icon by"
    idx_path = os.path.join(ROOT, "assets", "icons", "index.json")
    entry = (load_json(idx_path) if os.path.exists(idx_path) else {}).get(story.get("title"))
    if not entry or not entry.get("file"):
        return None, "no icon was found for this saint by the nightly lookup"
    if entry.get("is_icon") is False:
        return None, "the only image found doesn't look like an icon"
    if not os.path.exists(os.path.join(ROOT, entry["file"])):
        return None, "the icon file is missing"
    return entry, None


def licence_line(credit):
    lic = (credit or "").split("·")[-1].strip()
    if not lic or lic.lower() in ("public domain", "cc0", "cc0 1.0"):
        return ""
    return f"Icon: Wikimedia Commons, {lic}"


def tail(tags):
    return "\n\nFull day at the link in our bio.\n\n" + " ".join(tags)


SINGLE_TITLES = ("Evangelist|Confessor|Wonderworker|Martyr|Hieromartyr|Greatmartyr|Great|Bishop|Archbishop|"
                 "Metropolitan|Patriarch|Prophet|Apostle|Monk|Nun|Virgin|Holy|Righteous|Abbot|Hegumen|Healer|"
                 "Unmercenary|Theologian|Fool|Companions")


def heading_guess(name, text):
    """'Who he was', 'Who she was' or 'Who they were', used when the AI can't choose.
    Plural when the name speaks of several people ('Martyrs Thyrsus, Leucius …', 'Holy Ten Martyrs
    of Crete', 'Righteous Joachim and Anna'); otherwise he or she from the pronouns in the
    write-up's opening ('Virgin Martyr Juliana and Companions' is about her)."""
    n = re.sub(r"Equal-to-the-Apostles|among the Saints", "", name or "")
    if re.search(r"\b(Martyrs|Hieromartyrs|Saints|Sts|Fathers|Apostles|Prophets|Innocents|Youths|Children|"
                 r"Brothers|Sisters|Virgins|Monks|Elders)\b", n) \
            or re.search(r"\band\s+(?:(?:his|her)\s|(?!(?:" + SINGLE_TITLES + r")\b)[A-Z0-9])", n):
        return "Who they were"
    t = " ".join((text or "").split()[:150]).lower()
    count = lambda ws: len(re.findall(r"\b(?:" + "|".join(ws) + r")\b", t))
    return "Who she was" if count(["she", "her", "hers", "herself"]) > count(["he", "him", "his", "himself"]) \
        else "Who he was"


def intercession(name):
    n = re.sub(r"^(The|Our)\s+", "", name)
    if n.startswith("St "):
        return f"Saint {n[3:]}, pray to God for us."
    return f"Holy {n}, pray to God for us." if not n.startswith("Holy") else f"{n}, pray to God for us."


def nb_dots(text):
    """Keep '·' at the end of a line, never at the start of the next, and keep short titles
    ('St', 'Ven.', 'Sts') on the same line as the name after them."""
    text = (text or "").replace(" · ", "\u00a0· ")
    return re.sub(r"\b(St|Sts|Ven\.|Rt\.|Blv\.)\s+", "\\1\u00a0", text)


# ---------------------------------------------------------------- what the AI may write

class W:
    """A field the AI writes. `fallback` is used without AI or when its text fails the checks."""

    def __init__(self, instr, fallback, check=None, many=None):
        self.instr, self.fallback, self.check, self.many = instr, fallback, check, many


def walk(node, path=()):
    if isinstance(node, W):
        yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, path + (i,))


def get(node, path):
    for p in path:
        if isinstance(node, dict):
            node = node.get(p)
        elif isinstance(node, list) and isinstance(p, int) and p < len(node):
            node = node[p]
        else:
            return None
    return node


def put(node, path, value):
    for p in path[:-1]:
        node = node[p]
    node[path[-1]] = value


def for_prompt(node):
    if isinstance(node, W):
        return f"<WRITE: {node.instr}>"
    if isinstance(node, dict):
        return {k: for_prompt(v) for k, v in node.items()}
    if isinstance(node, list):
        return [for_prompt(v) for v in node]
    return node


def norm(text):
    text = (text or "").lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[^\w' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def quotes_in(text):
    return [q for q in re.findall(r"“([^”]{4,})”", text or "")] + re.findall(r'"([^"]{4,})"', text or "")


# --- checks: each returns a list of problems (empty = fine)

def check_text(maxlen=None, minlen=1):
    def f(v):
        if not isinstance(v, str) or len(v.strip()) < minlen:
            return ["must be a non-empty string"]
        return [f"too long ({len(v)} characters, at most {maxlen})"] if maxlen and len(v) > maxlen else []
    return f


def check_paragraphs(n, lo, hi):
    def f(v):
        if not isinstance(v, list) or len(v) != n or not all(isinstance(x, str) and x.strip() for x in v):
            return [f"must be a list of exactly {n} non-empty strings"]
        return [f"item {i + 1} has {words(x)} words; it must have {lo}–{hi}"
                for i, x in enumerate(v) if not lo - 3 <= words(x) <= hi + 5]
    return f


def check_caption(corpus, tags_allowed=HASHTAGS, need=None):
    """corpus: the source text, or a function returning it (all sources are known only at the end)."""
    def f(v):
        src = norm(corpus() if callable(corpus) else corpus)
        errs = []
        if not isinstance(v, str) or not v.strip():
            return ["must be a non-empty string"]
        first = v.split("\n", 1)[0]
        if len(first) >= 125:
            errs.append(f"the first line has {len(first)} characters; it must be under 125")
        if "Full day at the link in our bio." not in v:
            errs.append('must end with "Full day at the link in our bio." and then the hashtags')
        tags = re.findall(r"#\w+", v)
        if not 3 <= len(tags) <= 5 or any(t not in tags_allowed for t in tags):
            errs.append("needs three to five hashtags, only from: " + " ".join(tags_allowed))
        for q in quotes_in(v):
            if norm(q) and norm(q) not in src:
                errs.append(f"the quotation “{q[:60]}…” is not word for word in the sources; quote exactly or don't quote")
        for bad in ("🙏", "✝", "☦"):
            if bad in v:
                errs.append("no emoji")
        if need and need.lower() not in v.lower():
            errs.append(f"must mention {need}")
        return errs
    return f


def check_quote(corpus):
    src = norm(corpus)

    def f(v):
        if not isinstance(v, str) or not v.strip():
            return ["must be a non-empty string"]
        if norm(v) not in src:
            return ["must be copied word for word from the reading"]
        return [] if len(v) <= 170 else ["too long; one short line"]
    return f


def check_not_repeating(check, title):
    """Like `check`, but the text must not repeat the title (or its distinctive words)."""
    want = tokens(title)

    def f(v):
        errs = check(v)
        if not errs and want and want <= tokens(v):
            errs.append(f"repeats the title ({title!r}); say something else about the day")
        return errs
    return f


def check_choice(options):
    return lambda v: [] if v in options else [f"must be one of {options}"]


def check_exact(value):
    return lambda v: [] if v == value else [f"must be exactly {value!r}"]


# ---------------------------------------------------------------- the day's plan

class Draft:
    def __init__(self, date, use_ai=True, no_reel=False):
        self.date = D(date)
        self.ds = self.date.isoformat()
        self.day = day_file(self.date)
        if not self.day:
            raise SystemExit(f"Calendar data for {self.ds} is missing. Run the Fetch calendar days workflow in the Actions tab.")
        self.cfg = load_json(os.path.join(ROOT, "config.json"))
        self.use_ai = use_ai and ai.available()
        self.no_reel = no_reel
        self.sources = {}     # name -> text the AI may use (and quotations are checked against)
        self.notes = []       # for the pull request
        self.needs_detail = {}
        self.ai_problems = []
        self.body_only = False

    def source(self, name, text):
        if text:
            self.sources[name] = text

    # ---- what to post
    def principal(self):
        segs = segments(self.day)
        name = segs[0] if segs else "the saints of the day"
        story = match_story(self.day, name)
        return name, story

    def story(self, feed_name=None):
        d, day = self.date, self.day
        text, _ = fasting(day)
        sunday = d.weekday() == 6
        segs = segments(day)
        if is_feast(day):
            title = W("exactly feasts[0]", day["feasts"][0], check_exact(day["feasts"][0]))
        elif sunday and (day.get("titles") or [""])[0].find("Sunday") >= 0:
            title = W("exactly titles[0]", day["titles"][0], check_exact(day["titles"][0]))
        else:
            name = feed_name or (segs[0] if segs else "")
            title = W("the principal commemoration in plain words, as on the carousel if there is one "
                      "(e.g. 'Prophet Zephaniah', 'St John the Merciful'); under 40 characters",
                      name, check_text(40))
        if sunday:
            sub = W("exactly as given", f"The Lord’s Day · Tone {day.get('tone')}", None)
            sub = sub.fallback
        else:
            base = fast_name(day)
            shown = title.fallback if isinstance(title, W) else title
            sub = W("one short line saying what the day is, starting with "
                    + (f"'{base} · '" if base else "nothing special") + ", under 60 characters, only from the sources; "
                    "it must NOT repeat the title or the saint's name (say who they were instead, e.g. "
                    "'Nativity Fast · a martyr of Persia')",
                    base or " ", check_not_repeating(check_text(60), shown))
        others = [x for x in segs if x != title.fallback] if is_feast(day) else segs
        comm_fallback = " · ".join(others[:2])
        s = {
            "date_line": f"{d:%A} · {md(d)}",
            "title": title,
            "subtitle": sub,
            "week_line": week_line(day),
            "commemorating": W("one or two saints of the day, most important first, joined by ' · ', short forms "
                               "('Prophet Zephaniah · St Savva of Zvenigorod'); under 70 characters",
                               comm_fallback, check_text(70)),
            "fasting": text,
            "readings": story_readings(day),
            "accent": W(f"one of {ACCENTS}", accent_for(day, segs[0] if segs else ""), check_choice(ACCENTS)),
        }
        if not s["week_line"]:
            s.pop("week_line")
        return s

    def saint(self):
        d = self.date
        name, story = self.principal()
        needs, life = [], None
        text = story_text(story) if story else ""
        self.source("Write-up: " + (story or {}).get("title", name), text)
        if not story or words(text) < WRITEUP_MIN_WORDS:
            needs.append("write-up")
            self.needs_detail["write-up"] = (name, "the calendar has no write-up about this saint" if not story else
                                             f"the calendar's write-up is only {words(text)} words, too short for two paragraphs")
            life = ["Write-up needed: comment on the pull request with this saint's life.", ""]
        icon, why = icon_for(story)
        if icon and self.use_ai:
            icon, why = self.look_at_icon(icon, name)
        feed = {
            "kind": "saint",
            "accent": W(f"one of {ACCENTS}", accent_for(self.day, name), check_choice(ACCENTS)),
            "name": W("the saint's name as people know it, short, with title ('The Prophet Zephaniah', "
                      "'St John the Merciful', 'Martyrs Galaction and Episteme'); under 45 characters",
                      name, check_text(45)),
            "subtitle": W("title and place, only from the write-up ('Bishop of Colonia, monk of St Sabas'); under 55 characters",
                          "", check_text(55)),
            "dates": f"{short_md(d)} New Calendar · {short_md(old_calendar(d))} Old Calendar",
            "heading": W("'Who he was', 'Who she was' or 'Who they were'", heading_guess(name, text),
                         check_choice(["Who he was", "Who she was", "Who they were"])),
            "life": life if life else W(
                "exactly two short paragraphs of 25–45 words each, written ONLY from this saint's write-up in the "
                "sources: no facts from anywhere else, not even well-known ones",
                verbatim_paragraphs(text, 2, 45), check_paragraphs(2, 25, 45)),
            "intercession": W("'Holy Prophet Zephaniah, pray to God for us.' / 'Venerable Father Alypius, pray to God for us.'",
                              intercession(name), check_text(80)),
            "needs": needs,
        }
        if icon:
            feed["icon"], feed["icon_credit"] = icon["file"], icon.get("credit", "")
            self.notes.append(f"The icon was matched automatically to “{story['title']}” ({icon.get('page', 'no page')}): "
                              "please check it shows this saint and is an icon, not a building or a namesake. "
                              "To replace it, comment `icon:` with a link, or paste the image with the word icon.")
        else:
            needs.append("icon")
            self.needs_detail["icon"] = (name, why)
        feed["caption"] = W(
            "Instagram caption: first line 'Today (Month D, New Calendar) the Church remembers …'; then two or three "
            "short paragraphs only from the write-up; then the intercession; then 'Full day at the link in our bio.'; "
            "then 3–5 hashtags", self.saint_caption(name, text, feed), check_caption(self.corpus()))
        return feed, story

    def look_at_icon(self, icon, name):
        """Have the AI look at the automatically found image: an icon of a person, or not?"""
        try:
            reply = ai.ask_image(
                f"This image was found automatically for an Instagram post about the Orthodox saint “{name}”. "
                "Is it an icon, mosaic, fresco or painting depicting a person (a saint), rather than a building, "
                "relics, a tomb, an object, a seal, a map, text, or a modern photograph? "
                'Answer as JSON: {"is_icon": true or false, "what": "a few words saying what the image shows"}',
                os.path.join(ROOT, icon["file"]))
            if not reply:
                return icon, None
            start = reply.find("{")
            out, _ = json.JSONDecoder().raw_decode(reply[start:])
        except Exception as e:
            self.ai_problems.append(f"The icon couldn't be checked by the AI ({e}); please look at it.")
            return icon, None
        if out.get("is_icon") is False:
            return None, f"the only image found shows {out.get('what') or 'something other than an icon'}"
        return icon, None

    def saint_caption(self, name, text, feed):
        sents = re.split(r"(?<=[.!?])\s+", text)
        body = " ".join(sents[:3]).strip()
        cap = f"Today ({md(self.date)}, New Calendar) the Church remembers {name}."
        if body:
            cap += "\n\n" + body
        cap += "\n\n" + (feed["intercession"].fallback if isinstance(feed["intercession"], W) else feed["intercession"])
        return cap + tail(["#OrthodoxChristian", "#OrthodoxChurch", "#SaintOfTheDay", "#DailyPrayer"])

    def feast(self, fdate, fday):
        name = fday["feasts"][0]
        story = match_story(fday, name)
        text = story_text(story) if story else ""
        self.source("Write-up: " + (story or {}).get("title", name), text)
        needs, meaning = [], None
        if not story or words(text) < WRITEUP_MIN_WORDS:
            needs.append("write-up")
            self.needs_detail["write-up"] = (name, "the calendar has no write-up about this feast" if not story else
                                             f"the calendar's write-up is only {words(text)} words")
            meaning = ["Write-up needed: comment on the pull request with what this feast celebrates.", "", ""]
        # Readings: prefer the ones whose description names the feast.
        groups = reading_groups(fday)
        named = [g for g in groups if g[0]]
        pick = max(named, key=lambda g: len(tokens(g[0]) & tokens(name))) if named else (groups[0] if groups else None)
        refs = pick[1] if pick else []
        great = is_great(fday)
        when = "today" if fdate == self.date else f"on {wmd(fdate)}"
        feed = {
            "kind": "feast",
            "accent": "feast",
            "kicker": "Great Feast" if great else "Feast",
            "name": name,
            "subtitle": W("one short line saying what the feast is, only from the write-up; under 70 characters, ends with a full stop",
                          "", check_text(70)),
            "date": wmd(fdate),
            "second": f"Old Calendar: {wmd(old_calendar(fdate))}",
            "meaning": meaning if meaning else W(
                "exactly three sentences of 20–30 words each, written ONLY from the feast's write-up in the sources",
                verbatim_paragraphs(text, 3, 34, one_sentence=True), check_paragraphs(3, 20, 30)),
            "kept": [
                {"label": "Fasting", "text": fasting_sentence(fday)},
                {"label": "Services", "text": services_sentence(fday.get("feast_level"))},
                {"label": "Readings", "text": (" and ".join(refs) + ".") if refs else "The day's readings."},
            ],
            "needs": needs,
        }
        cap_fallback = (f"Coming {when.replace('on ', 'on ')}: the feast of {name} (New Calendar)." if fdate != self.date
                        else f"Today ({md(fdate)}, New Calendar): the feast of {name}.")
        if text:
            cap_fallback += "\n\n" + " ".join(re.split(r"(?<=[.!?])\s+", text)[:3])
        feed["caption"] = W(
            f"Instagram caption: first line says the feast is {when} ({md(fdate)}, New Calendar) and names it exactly "
            f"'{name}'; two or three short paragraphs only from the write-up and the kept rows; "
            "'Full day at the link in our bio.'; 3–5 hashtags",
            cap_fallback + tail(["#OrthodoxChristian", "#OrthodoxChurch", "#OrthodoxFeasts"]),
            check_caption(self.corpus(), need=name))
        return feed, story

    def week_ahead(self):
        d = self.date
        rows, info = [], []
        for i in range(7):
            x = d + dt.timedelta(days=i)
            f = day_file(x)
            if not f:
                continue
            fast, kind = fasting(f)
            segs = segments(f)
            if is_feast(f):
                t = W(f"exactly {f['feasts'][0]!r} (a feast)", f["feasts"][0], check_exact(f["feasts"][0]))
            elif x.weekday() == 6 and "Sunday" in (f.get("titles") or [""])[0]:
                t = f["titles"][0]
            else:
                t = W("the main commemoration in short form (under 40 characters); never call it a feast",
                      segs[0] if segs else "", check_text(40))
            rows.append({"day": f"{x:%a} {x.day}", "title": t, "fast": fast, "fast_kind": kind})
            info.append({"date": wmd(x), "feasts": f.get("feasts") or [], "summary": f.get("summary_title"),
                         "fast": fast})
        self.source("The week", json.dumps(info, ensure_ascii=False))
        last = d + dt.timedelta(days=6)
        range_line = f"{md(d)} – {last.day}" if last.month == d.month else f"{md(d)} – {md(last)}"
        feed = {"kind": "week_ahead", "accent": "ordinary", "range_line": range_line, "rows": rows}
        bd, bf = pick_feast(d, 7)
        if bd:
            feed["banner"] = f"{bd:%A}: {bf['feasts'][0]}"
        # The end card: the next feast after this week, or a fast that begins soon.
        end = None
        for i in range(7, 40):
            x = d + dt.timedelta(days=i)
            f = day_file(x)
            if f is None:
                break
            if is_feast(f):
                st = match_story(f, f["feasts"][0])
                self.source("Write-up: " + (st or {}).get("title", f["feasts"][0]), story_text(st) if st else "")
                end = {"kicker": "Coming next", "title": f["feasts"][0], "date": wmd(x),
                       "line": W("one short phrase about this feast, from its write-up, that makes sense on its own "
                                 "(not a fragment of its name); under 90 characters", "A feast of the Church year.",
                                 check_text(90)),
                       "accent": "feast"}
                break
            prev = day_file(x - dt.timedelta(days=1))
            if prev and (prev.get("fast_level") or 0) <= 1 < (f.get("fast_level") or 0):
                end = {"kicker": "Coming next", "title": f.get("fast_level_desc") or "The fast", "date": f"Begins {wmd(x)}",
                       "line": "A season of prayer and fasting begins.", "accent": "lent"}
                break
        feed["end"] = end or {"kicker": "Until next Sunday", "title": "Have a blessed week", "date": "",
                              "line": "Follow along each day at orthodoxdaily.net.", "accent": "feast"}
        fallback = (f"The week ahead, {range_line} (New Calendar): feasts, saints and fasting at a glance."
                    + (f"\n\nThis week: {bf['feasts'][0]} on {bd:%A}." if bd else "")
                    + (f"\n\nComing next: {end['title']} on {end['date']}." if end and end["kicker"] == "Coming next" and "Begins" not in end["date"] else "")
                    + tail(["#OrthodoxChristian", "#OrthodoxChurch", "#SaintOfTheDay", "#OrthodoxFeasts"]))
        feed["caption"] = W("Instagram caption: first line 'The week ahead, <range> (New Calendar): feasts, saints and "
                            "fasting at a glance.'; two or three short paragraphs about the week's feasts, saints and fasting "
                            "(say feast only for days with feasts); 'Coming next: …'; 'Full day at the link in our bio.'; 3–5 hashtags",
                            fallback, check_caption(self.corpus()))
        return feed

    def word(self):
        d, day = self.date, self.day
        i = gospel_index(day)
        if i is None:
            self.notes.append("There's no Gospel or Epistle today, so there's no Word carousel.")
            return None
        r = day["readings"][i]
        book, ref = reading_book(r), reading_ref(r)
        text = scripture_text(day, i)
        self.source(f"Reading: {ref}", text)
        if book in GOSPELS:
            intro, title = "The Gospel according to", book
        else:
            intro, title, _ = EPISTLES.get(book, ("The reading from", book, None))
        what = "Gospel" if r["source"] == "Gospel" else "Epistle"
        fallback = (f"Today’s {what} ({wmd(d)}, New Calendar): {ref}.\n\n“{last_line(text)}”"
                    + tail(["#OrthodoxChristian", "#OrthodoxChurch", "#GospelOfTheDay" if what == "Gospel" else "#Scripture",
                            "#DailyPrayer"]))
        return {
            "kind": "word", "accent": "ordinary", "reading": {"index": i},
            "book_intro": intro, "book_title": title, "ref_line": ref_line(ref),
            "context": f"{what} for {wmd(d)}", "translation": "World English Bible",
            "caption": W(f"Instagram caption: first line 'Today’s {what} ({wmd(d)}, New Calendar): {ref}, <what it is about>.'; "
                         "one or two short quotations copied word for word from the reading; a sentence on what happens; "
                         "'Full day at the link in our bio.'; 3–5 hashtags", fallback, check_caption(self.corpus())),
        }

    def psalm_reel(self):
        from .psalm_plan import for_date
        plan = for_date(self.date)
        name, a, b = plan["name"], plan["from"], plan["to"]
        verses = psalm_verses(name, a, b)
        text = " ".join(v["t"] for v in verses)
        self.source(f"{name}:{a}–{b}", text)
        part = plan.get("part")
        kicker = f"A psalm to pray · Part {part}" if part else "A psalm to pray · Wednesday"
        cont = ""
        if part:
            i, n = part.split(" of ")
            cont = " The psalm continues next Wednesday." if i != n else " The psalm concludes this week."
        title = {"kicker": kicker, "title": name,
                 "subtitle": W("a few words from the psalm's opening, word for word, under 45 characters",
                               first_clause(next((v["t"] for v in verses if not re.match(
                                   r"^(For the end|A Psalm|A Song|An Ode|Of David|For instruction|An instruction|A Prayer|Alleluia)",
                                   v["t"], re.I)), verses[0]["t"])), check_quote(text))}
        fallback = (f"A psalm to pray this Wednesday ({md(self.date)}, New Calendar): {name}, verses {a}–{b}."
                    f"\n\n“{last_line(text)}”" + (f"\n\n{cont.strip()}" if cont else "")
                    + tail(["#OrthodoxChristian", "#OrthodoxChurch", "#Psalms", "#DailyPrayer", "#Scripture"]))
        return {
            "kind": "psalm", "mood": "dawn", "psalm": {"name": name, "from": a, "to": b}, "title": title,
            "end": {"quote": W("one short line from these verses, word for word", last_line(text), check_quote(text))},
            "footer": "orthodoxdaily.net · Septuagint (LXX2012)",
            "caption": W(f"Instagram caption: first line 'A psalm to pray this Wednesday ({md(self.date)}, New Calendar): "
                         f"{name}, verses {a}–{b}{', part ' + part if part else ''}.'; one or two quotations word for word "
                         f"from the verses;{cont} 'Full day at the link in our bio.'; 3–5 hashtags",
                         fallback, check_caption(self.corpus(), need="continues next Wednesday" if cont.startswith(" The psalm continues") else None)),
        }

    def saturday_reel(self):
        d, day = self.date, self.day
        rs = day.get("readings") or []
        vi = next((i for i, r in enumerate(rs) if r.get("source") == "Vespers"), None)
        if vi is not None:
            r = rs[vi]
            text = scripture_text(day, vi)
            self.source(f"Vespers reading: {reading_ref(r)}", text)
            ot = r.get("book") == "OT"
            reel = {"kind": "vespers", "style": "vespers", "reading": {"index": vi},
                    "title": {"kicker": "Saturday evening", "title": "Vespers", "subtitle": f"readings for {md(d)}",
                              "translation": "Septuagint" if ot else "World English Bible"},
                    "end": {"quote": W("one short line from the reading, word for word", last_line(text), check_quote(text))},
                    "footer": "orthodoxdaily.net"}
            book = reading_book(r)
            if book in EPISTLES:
                intro = EPISTLES[book][2] or f"The reading from the {EPISTLES[book][0].replace('The ', '').replace('St ', 'Saint ')} {EPISTLES[book][1]}."
                reel["voice"] = {"intro": intro, "closing": ""}
            what = f"the first Vespers reading, {reading_ref(r)}"
        else:
            i = gospel_index(day)
            if i is None:
                return None
            r = rs[i]
            ref = reading_ref(r)
            text = scripture_text(day, i)
            self.source(f"Gospel: {ref}", text)
            t = short_ref(ref)
            reel = {"kind": "gospel", "mood": "dawn", "reading": {"index": i},
                    "title": {"kicker": f"The Gospel · {wmd(d)}", "title": t,
                              "subtitle": W("a short theme of the reading in a few plain words, lower case, under 40 characters",
                                            "read aloud", check_text(40))},
                    "end": {"quote": W("one line from the reading, word for word", last_line(text), check_quote(text))},
                    "footer": "orthodoxdaily.net · World English Bible"}
            if len(t) > 12:
                reel["title"]["size"] = 140
            what = f"the Gospel, {ref}"
        fallback = (f"{'Saturday evening Vespers' if vi is not None else 'The Gospel'} for {wmd(d)} (New Calendar): {what}, read aloud."
                    f"\n\n“{last_line(text)}”" + tail(["#OrthodoxChristian", "#OrthodoxChurch", "#Scripture", "#DailyPrayer"]))
        reel["caption"] = W(f"Instagram caption for the Reel of {what}: first line says what it is and the date "
                            f"({wmd(d)}, New Calendar); one or two quotations word for word from the reading; one line on "
                            "today's saints from the sources; 'Full day at the link in our bio.'; 3–5 hashtags",
                            fallback, check_caption(self.corpus()))
        return reel

    def feature(self):
        from .feature_plan import for_date
        fid = for_date(self.ds)["feature"]
        feat = next(f for f in load_json(os.path.join(ROOT, "features.json"))["features"] if f["id"] == fid)
        about = feat.get("about", "")
        self.source(f"Website feature: {feat.get('title')}", about)
        tags = ["#OrthodoxChristian", "#OrthodoxChurch", "#DailyPrayer", "#OrthodoxFeasts"]
        fallback = f"From the website: {feat.get('title')}.\n\n{about}" + tail(tags[:3])
        return {"kind": "feature", "feature": fid,
                "caption": W("Instagram caption only from the feature's 'about' text: what it is, where to find it, why it "
                             "helps someone pray or keep the Church year; never claim more than 'about' says; if it mentions "
                             "AI, say plainly the text is written by AI; 'Full day at the link in our bio.'; hashtags only from "
                             + " ".join(tags), fallback, check_caption(self.corpus(), tags_allowed=tags))}

    def corpus(self):
        return lambda: "\n\n".join(self.sources.values())

    # ---- assemble
    def plan(self):
        d, day = self.date, self.day
        wd = d.weekday()  # Monday 0 … Sunday 6
        feed, reel, subject_story, name_for_story = None, None, None, None
        if is_great(day) and not explained_before(self.ds, d, day["feasts"][0]):
            feed, subject_story = self.feast(d, day)
        elif wd == 6:
            feed = self.week_ahead()
        elif wd in (0, 3):
            feed, subject_story = self.saint()
            name_for_story = feed["name"]
        elif wd == 1:
            feed = self.word()
        elif wd == 4:
            fd, fday = pick_feast(d, 9, self.ds)
            if fd:
                feed, subject_story = self.feast(fd, fday)
            else:
                feed = self.feature()
        if wd == 2 and not self.no_reel:
            reel = self.psalm_reel()
        elif wd == 5 and not self.no_reel:
            reel = self.saturday_reel()
        # Today's own write-ups (first few) so the Story and captions can name the saints correctly.
        for s in (day.get("stories") or [])[:3]:
            self.source("Write-up: " + s.get("title", ""), story_text(s)[:2500])
        self.source("Calendar", json.dumps({k: day.get(k) for k in
                                            ("titles", "summary_title", "feasts", "saints", "fast_level_desc",
                                             "fast_exception_desc", "tone")}, ensure_ascii=False))
        name_hint = name_for_story.fallback if isinstance(name_for_story, W) else name_for_story
        content = {"date": self.ds, "story": self.story(name_hint)}
        if feed:
            content["feed"] = feed
        if reel:
            content["reel"] = reel
        return content


# ---------------------------------------------------------------- filling in the words

SYSTEM = """You write the daily Instagram posts for Orthodox Daily (orthodoxdaily.net), an Eastern Orthodox
Christian calendar (New Calendar, Slavic tradition). Calm, reverent, plain. Liturgically exact. Never polemical.
No emoji. Never invent facts: write ONLY from the SOURCES given, never from memory, not even well-known facts.
If the sources say little, say less. Quote Scripture or any text only word for word from the SOURCES.
Use curly quotes “ ” for quotations. Name the calendar as "New Calendar".
Answer with one JSON object only, no commentary."""


def fill(content, draft):
    fields = list(walk(content))

    answers = {}
    if draft.use_ai and fields:
        rules = automation_rules()
        examples = past_examples(draft.ds, content)
        errors, failed = None, False
        for attempt in range(2):
            prompt = (
                f"Today is {wmd(draft.date)} ({draft.ds}).\n\n"
                "Fill in every \"<WRITE: …>\" value in this JSON, following its instruction. Keep every other value and "
                "the structure exactly as they are. Return the whole JSON object.\n\n"
                f"JSON:\n{json.dumps(for_prompt(content), ensure_ascii=False, indent=1)}\n\n"
                + (f"Your last answer had these problems; fix them:\n" + "\n".join(errors) + "\n\n" if errors else "")
                + "SOURCES (the only facts and words you may use):\n"
                + "\n\n".join(f"### {k}\n{v}" for k, v in draft.sources.items())
                + f"\n\nTHE HOUSE RULES (from AUTOMATION.md):\n{rules}\n\n"
                + (f"EARLIER POSTS OF THE SAME KIND (for tone and form only; their facts are not sources):\n{examples}\n" if examples else "")
            )
            try:
                out = ai.ask_json(SYSTEM, prompt)
            except Exception as e:  # network, quota, bad JSON: fall back to templates
                draft.ai_problems.append(f"The AI could not be used ({e}); templates were used instead.")
                failed = True
                break
            errors = []
            for path, w in fields:
                if path in answers:
                    continue
                v = get(out, path)
                probs = (w.check(v) if w.check else ([] if isinstance(v, str) and v.strip() else ["missing"]))
                if probs:
                    errors.append(f"- {'.'.join(map(str, path))}: " + "; ".join(probs))
                else:
                    answers[path] = v
            if not errors:
                break
        for path, w in fields:
            if path not in answers and not failed:
                draft.ai_problems.append(f"`{'.'.join(map(str, path))}`: the AI's text didn't pass the checks, so a plain template was used.")

    for path, w in fields:
        if path in answers:
            put(content, path, answers[path])
        elif w.fallback is None:  # a life or meaning with no usable AI text: ask for it
            feed = content["feed"]
            if feed["kind"] == "saint":
                put(content, path, ["Write-up needed: comment on the pull request with this saint's life.", ""])
            else:
                put(content, path, ["Write-up needed: comment on the pull request with what this feast celebrates.", "", ""])
            if "write-up" not in feed["needs"]:
                feed["needs"].append("write-up")
                draft.needs_detail["write-up"] = (feed["name"], "the AI is not set up or its text didn't pass the checks")
        else:
            put(content, path, w.fallback)
    return answers


def automation_rules():
    text = open(os.path.join(ROOT, "AUTOMATION.md"), encoding="utf-8").read()
    m = re.search(r"## 2\..*?(?=\n## 3\.)", text, re.S)
    return (m.group(0) if m else text)[:12000]


def past_examples(ds, content, n=2):
    kind = (content.get("feed") or {}).get("kind")
    rkind = (content.get("reel") or {}).get("kind")
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, "posts", "*", "content.json")), reverse=True):
        if os.path.basename(os.path.dirname(p)) >= ds:
            continue
        try:
            c = load_json(p)
        except Exception:
            continue
        if ((c.get("feed") or {}).get("kind") == kind and kind) or ((c.get("reel") or {}).get("kind") == rkind and rkind):
            if "Write-up needed" in json.dumps(c):
                continue
            out.append(json.dumps(c, ensure_ascii=False, indent=1))
        if len(out) >= n:
            break
    return "\n\n".join(out)


def fact_check(content, draft, answers):
    """Ask the AI to list anything in its own texts that the sources don't support."""
    if not draft.use_ai or not answers:
        return []
    written = {".".join(map(str, p)): v for p, v in answers.items()}
    # The post's own details (dates, fasting, services, readings) come from the calendar in code:
    # show them as sources too, so the check doesn't flag the caption for repeating them.
    fixed = json.loads(json.dumps(content))
    for p in answers:
        node = fixed
        for k in p[:-1]:
            node = node[k]
        node[p[-1]] = "(written)"
    prompt = ("Here are texts written for Instagram, and the SOURCES they had to be written from.\n"
              "List every statement of fact in the texts that the SOURCES do not support (names, places, dates, numbers, "
              "events, practices). Ignore style, generic piety (e.g. 'pray to God for us') and the calendar name. "
              'Answer as JSON: {"unsupported": ["field: the statement", ...]} (an empty list if everything is supported).\n\n'
              f"TEXTS:\n{json.dumps(written, ensure_ascii=False, indent=1)}\n\nSOURCES:\n"
              + f"### The post's details, from the calendar (correct)\n{json.dumps(fixed, ensure_ascii=False)}\n\n"
              + "\n\n".join(f"### {k}\n{v}" for k, v in draft.sources.items()))
    try:
        out = ai.ask_json("You check facts strictly against the given sources. Answer with JSON only.", prompt)
        return [str(x) for x in (out or {}).get("unsupported", [])][:10]
    except Exception as e:
        return [f"(the fact check could not run: {e})"]


# ---------------------------------------------------------------- pull request text

def pr_text(content, draft, flagged):
    d = draft.date
    title = f"Posts for {d:%A}, {md(d)}"
    feed, reel = content.get("feed") or {}, content.get("reel")
    needs = feed.get("needs") or []
    lines = []
    for n in needs:
        who, why = draft.needs_detail.get(n, (feed.get("name", ""), ""))
        if n == "icon":
            lines.append(f"**Icon needed for {who}**{f' ({why})' if why else ''}. Comment on this pull request with `icon:` and a link to the "
                         "image, or paste the image into a comment with the word icon.")
        if n == "write-up":
            lines.append(f"**Write-up needed for {who}**{f' ({why})' if why else ''}. Comment on this pull request with `write-up:` and then "
                         "the text (from a source you trust); the slides are written only from it.")
    if flagged:
        lines.append("⚠️ **Please check these before approving.** The AI's own check couldn't find them in the day's write-ups:\n"
                     + "\n".join(f"- {x}" for x in flagged))
    for p in draft.ai_problems:
        lines.append("ℹ️ " + p)
    for n in draft.notes:
        lines.append("🖼️ " + n if "icon" in n else "ℹ️ " + n)
    raw = f"https://raw.githubusercontent.com/{os.environ.get('GITHUB_REPOSITORY', 'nikaptushkina/orthodox-daily-social')}/posts/{draft.ds}/posts/{draft.ds}/preview.jpg"
    lines.append(f"![preview]({raw})")
    parts = ["Story"]
    kinds = {"saint": "saint carousel", "feast": "feast carousel", "week_ahead": "week-ahead carousel",
             "word": "Gospel carousel", "feature": "“From the website” carousel"}
    if feed:
        parts.append(kinds.get(feed.get("kind"), "carousel"))
    if reel:
        parts.append({"psalm": "psalm Reel", "vespers": "Vespers Reel", "gospel": "Gospel Reel"}.get(reel.get("kind"), "Reel"))
    s = content["story"]
    lines.append(f"**In it:** {', '.join(parts)}. Today: {s['title']}"
                 + (f" ({s.get('commemorating').replace(chr(160), ' ')})" if s.get("commemorating") and s.get("commemorating") != s["title"] else "")
                 + f". Fasting: {s['fasting'].lower()}.")
    for label, item in (("Carousel caption", feed), ("Reel caption", reel)):
        if item and item.get("caption"):
            lines.append(f"**{label}:**\n\n" + "\n".join("> " + l if l else ">" for l in item["caption"].split("\n")))
    if reel:
        lines.append("The Reel's voice and music are being added; this pull request becomes ready to approve in about "
                     "15 minutes, with a link to watch it.")
    t = draft.cfg["posting_times"][f"{d:%A}".lower()]
    h, m = map(int, t.split(":"))
    nice = f"{(h - 1) % 12 + 1}{':%02d' % m if m else ''} {'am' if h < 12 else 'pm'} Pacific"
    lines.append(f"Merge to approve: the Story posts right away and the feed post at its posting time ({nice}). "
                 f"To change a caption or any text, edit `posts/{draft.ds}/content.json` in this pull request (the images "
                 "are rebuilt by themselves). To skip today, close the pull request.")
    s = ai.settings()
    who = f"{s['provider']} {s['model']}".strip() if draft.use_ai else "templates (no AI key set)"
    if draft.body_only:
        lines.append("<sub>Opened by the *Rebuild a day's images* workflow from your edit of content.json.</sub>")
    else:
        lines.append(f"<sub>Drafted on GitHub by the *Draft the day's posts* workflow · words by {who} · "
                     "Scripture word for word from the day's data.</sub>")
    return title, "\n\n".join(lines)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date")
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--no-reel", action="store_true")
    ap.add_argument("--out", help="folder for the pull request's title.txt and body.md")
    ap.add_argument("--body-only", action="store_true",
                    help="don't draft: write the pull request's title and body for the existing content.json")
    args = ap.parse_args()

    if args.body_only:
        draft = Draft(args.date, use_ai=False)
        draft.body_only = True
        content = load_json(os.path.join(ROOT, "posts", draft.ds, "content.json"))
        title, body = pr_text(content, draft, [])
        os.makedirs(args.out or ".", exist_ok=True)
        open(os.path.join(args.out or ".", "title.txt"), "w", encoding="utf-8").write(title)
        open(os.path.join(args.out or ".", "body.md"), "w", encoding="utf-8").write(body)
        feed = content.get("feed") or {}
        open(os.path.join(args.out or ".", "flags.json"), "w").write(json.dumps({
            "needs": feed.get("needs") or [], "reel": bool(content.get("reel")), "flagged": False}))
        return 0

    draft = Draft(args.date, use_ai=not args.no_ai, no_reel=args.no_reel)
    content = draft.plan()
    answers = fill(content, draft)
    # Tidy: keep '·' at line ends in the Story; add the icon licence line when it needs attribution.
    content["story"]["commemorating"] = nb_dots(content["story"].get("commemorating"))
    for k in ("subtitle", "commemorating"):
        if not (content["story"].get(k) or "").strip():
            content["story"].pop(k, None)
    feed = content.get("feed")
    if feed and feed.get("kind") == "saint" and feed.get("icon_credit"):
        line = licence_line(feed["icon_credit"])
        if line and line not in feed["caption"]:
            feed["caption"] = feed["caption"].rstrip() + "\n" + line
    if feed and feed.get("kind") == "feast" and not feed.get("subtitle"):
        feed["subtitle"] = f"Kept on {wmd(D(args.date))}." if feed["date"] == wmd(D(args.date)) else f"Kept on {feed['date']}."
    if feed and feed.get("kind") == "saint" and not feed.get("subtitle"):
        feed.pop("subtitle")
    flagged = fact_check(content, draft, answers)

    outdir = os.path.join(ROOT, "posts", draft.ds)
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "content.json"), "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=1)
        f.write("\n")
    title, body = pr_text(content, draft, flagged)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        open(os.path.join(args.out, "title.txt"), "w", encoding="utf-8").write(title)
        open(os.path.join(args.out, "body.md"), "w", encoding="utf-8").write(body)
        open(os.path.join(args.out, "flags.json"), "w").write(json.dumps({
            "needs": (feed or {}).get("needs") or [], "reel": bool(content.get("reel")),
            "flagged": bool(flagged or draft.ai_problems)}))
    print(json.dumps({"date": draft.ds, "feed": (feed or {}).get("kind"), "reel": (content.get("reel") or {}).get("kind"),
                      "needs": (feed or {}).get("needs") or [], "ai": draft.use_ai, "flagged": flagged,
                      "problems": draft.ai_problems}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

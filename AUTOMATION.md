# The daily procedure (for the morning task)

This file is the instruction set the 9 am scheduled task follows. A person can follow it too, and the *Draft the day's posts* workflow follows the same rules in code (`social/draft.py`) when it drafts a day on GitHub. If you change a rule here, change it there too.
Everything happens in this repository; nothing is posted until the day's pull request is merged, and feed posts then wait for their posting time.

## 0. Setup

```
git clone https://github.com/nikaptushkina/orthodox-daily-social
cd orthodox-daily-social
```

- `D` = today's date in America/Los_Angeles, as `YYYY-MM-DD`. The weekday is D's weekday.
- If a branch named `posts/D` already exists (`git ls-remote origin posts/D` prints a line), stop: today is already drafted.
- Read `config.json` (calendar, tradition, translations) and `days/D.json` (today's calendar data, saved overnight by the "Fetch calendar days" workflow). Also read the following days in `days/` when the weekday needs them.
- If `days/D.json` is missing, stop and report: "Calendar data for D is missing. Run the Fetch calendar days workflow in the Actions tab."

## 1. Decide what to post

Every day: the **Story**. Plus, by weekday:

| Weekday | Feed post (`feed.kind`) | Reel (`reel`) |
| --- | --- | --- |
| Sunday | `week_ahead`: today to Saturday | none |
| Monday | `saint`: today's principal saint | none |
| Tuesday | `word`: today's Gospel (the Epistle if there is no Gospel) | none |
| Wednesday | none | The psalm printed by `python3 -m social.psalm_plan D` (the weekly rotation through the whole Psalter; never pick one yourself) |
| Thursday | `saint`: today's principal saint | none |
| Friday | `feast`: the most significant feast in the coming 8 days (D to D+8), where a feast is a day whose `feasts` list in `days/` is not empty (exactly the days orthodoxdaily.net highlights in light blue and shows a feast card for). Great Feasts first, then the highest `feast_level`, then the nearest. If no day in the window has a feast, make a `feature` carousel ("From the website") for the feature printed by `python3 -m social.feature_plan D` | none |
| Saturday | none | The dark Vespers Reel if `days/D.json` has readings whose `source` is `Vespers`; otherwise today's Gospel |

On a Great Feast (or Pascha), make the feed post a `feast` explainer for that feast, whatever the weekday.

**When something is missing** (a saint's icon, a saint's or feast's write-up): never skip the post and never fill the gap from memory. Add a `"needs"` list to the feed, e.g. `"needs": ["icon", "write-up"]`, open the pull request as a draft (step 4) and ask the person. A feast with no write-up about `feasts[0]` gets `meaning: ["Write-up needed: reply in the Claude chat with what this feast celebrates.", "", ""]` and `"write-up"` in `needs`.

**What counts as a feast**: only days whose `feasts` list in `days/YYYY-MM-DD.json` is not empty, as on orthodoxdaily.net. **Its name is always `feasts[0]`**, the first entry, which is what the site's feast card shows, even when the day lists a second feast (November 8: "Synaxis of the Holy Unmercenaries", not the Archangel Michael feast listed after it). Use that name everywhere: the Story, the week-ahead rows, banner and end card, and the Friday feast explainer. A well-known saint with no entry in `feasts` (for example Cosmas and Damian on November 1) is a commemoration, not a feast: never call it a feast.

## 2. Write `posts/D/content.json`

Write only text here. Scripture is never typed: `reading.index` points into `days/D.json` `readings`, and psalms come from `assets/psalter-lxx2012.json`, word for word.

```json
{
  "date": "D",
  "story": {
    "date_line": "Saturday · October 24",
    "title": "Demetrius Saturday",
    "subtitle": "A memorial Saturday: we pray for the departed",
    "week_line": "Saturday of the 21st week after Pentecost",
    "commemorating": "Martyr Arethas and Companions",
    "fasting": "No fast",
    "readings": [
      {"label": "Readings of the day", "refs": ["2 Corinthians 3:12–18", "Luke 7:1–10"]},
      {"label": "For the departed", "refs": ["1 Thessalonians 4:13–17", "John 5:24–30"]}
    ],
    "accent": "ordinary"
  },
  "feed": { "kind": "...", "caption": "...", "...": "fields below" },
  "reel": { "...": "fields below", "caption": "..." }
}
```

**Story** (every day), from `days/D.json`:
- `title`: the feast (`feasts[0]`) when the day has one, otherwise the principal commemoration, in plain words (from `titles[0]`, `summary_title`, `saints`). `subtitle`: one short line saying what the day is, if useful. `week_line`: the liturgical week (`titles[1]` when it reads like "Saturday of the 21st week after Pentecost").
- `commemorating`: one or two saints, the most important first. `fasting`: from `fast_level_desc` and `fast_exception_desc`, written simply ("No fast", "Fast day", "Fish allowed", "Wine and oil allowed", "Strict fast").
- `readings`: the day's Epistle and Gospel as "Book C:V–V" (en dash), then a second group for extra readings with their `description` as the label ("For the departed", "For the saint"). At most two groups.

**Feed kinds** (every carousel also needs `caption` and `accent`):
- `week_ahead`: `range_line` ("October 25 – 31"), `rows` (up to 7: `day` "Sun 25", `title` the feast (`feasts[0]`) or else the main commemoration, `fast` short text, `fast_kind` one of `none` `fast` `fish` `dairy`), optional `banner` (the week's feast, if a day in it has one: "Monday: Greatmartyr Demetrius"), and `end` (`kicker`, `title`, `date`, optional `second` (the Old Calendar date when it helps), `line`, `accent`): the next feast after this week found in `days/` (kicker "Coming next"), or a fast that begins soon, or else "Have a blessed week". The end card is always gold, whatever `accent` says. The end card's `line` must make sense read on its own, in plain words: one short phrase about the feast, never a fragment of its name (not "and of all the Bodiless Powers").
- `saint`: `name`, `subtitle` (title and place), `dates` ("Oct 26 New Calendar · Nov 8 Old Calendar"), `heading` ("Who he was" / "Who she was" / "Who they were"), `life` (two short paragraphs, 25–45 words each, written **only** from that saint's own write-up in `days/D.json` `stories`: no facts from anywhere else, not even well-known ones), `intercession` ("Holy Great-martyr Demetrios, pray to God for us.").
  - **Icon**: look up the saint's story `title` (exactly as in `days/D.json` `stories`) in `assets/icons/index.json`, which the nightly fetch fills using orthodoxdaily.net's own icon lookup. If the entry has a `file`, **check it before using it**: the lookup is automatic and is sometimes wrong. Its `page` must be the Wikipedia article about this same saint (not a namesake: "Anastasia of Sirmium" is not "Anastasia the Roman"), and when you open the image it must be an icon, mosaic or fresco of a person, not a building, a well, a seal, a map or a modern photo. Only then add `"icon": "<file>"` and `"icon_credit": "<credit>"` to the feed. The slide shows no credit. If the credit names a licence other than "Public domain" or "CC0" (for example "CC BY-SA 4.0"), the licence requires attribution: end the caption, after the hashtags, with one line "Icon: Wikimedia Commons, CC BY-SA 4.0". If there is no entry, its `file` is null, or the check fails, leave `icon` out (the cross is shown), open the pull request as a draft, and ask for one (see step 4), saying why ("the only image found was of a different saint"). Add `"icon"` to `needs`. Never search for or download an icon yourself.
  - **Write-up**: if the saint has no write-up in `stories` (or it's too short to write two paragraphs from), don't write the life from memory and don't skip the saint. Set `life` to `["Write-up needed: reply in the Claude chat with this saint's life.", ""]` and add `"write-up"` to `needs` (below).
- `word`: `reading` (`{"index": N}`), `book_intro` ("The Gospel according to", "The Epistle of St Paul to the", "The Acts of the"), `book_title` ("Luke", "Romans", "Apostles"), `ref_line` ("Chapter 7, verses 1–10"), `context` ("Gospel for Tuesday, October 27"), `translation` ("World English Bible"). Pages are built automatically.
- `feature` ("From the website", Friday with no feast coming): `{"kind": "feature", "feature": "<id from social.feature_plan>", "caption": "..."}`. The slides' text and the real screenshots come from `features.json` and `assets/site/`; don't change them. Write the caption only from that feature's `about` text in `features.json`: what it is, where to find it, why it helps someone pray or keep the Church year. Never claim more than `about` says. If `about` mentions AI, say plainly that the text is written by AI. Hashtags from #OrthodoxChristian #OrthodoxChurch #DailyPrayer #OrthodoxFeasts.
- `feast` (always gold, whatever `accent` says): `kicker` ("Great Feast", "Feast"), `name`, `subtitle` (one short line, e.g. "Forty days of preparation for the Nativity of Christ."), `date` ("Saturday, November 21"), optional `second` ("Old Calendar: Friday, December 4"), `meaning` (exactly three sentences of 20–30 words, written **only** from the feast's own write-up: the entry in `stories` that is about `feasts[0]` itself, usually the first one), `kept` (three rows, one sentence each, all from the data, never from memory):
  - `Fasting`: from `fast_level_desc` and `fast_exception_desc` for the feast day.
  - `Services`: from `feast_level` only: 7 or 8 "One of the Twelve Great Feasts, kept with an All-night Vigil on the eve."; 5 or 6 "Kept with an All-night Vigil on the eve."; 4 "Kept with a Polyeleos at Matins."; 3 or lower "Its hymns are added to the day's services."
  - `Readings`: the feast's Epistle and Gospel references from that day's `readings` (prefer the ones whose `description` names the feast), written like "Philippians 2:5–11 and Luke 10:38–42".
  Never quote hymns or prayers from memory.

**Reel**:
- Psalm (Wednesday): copy `name`, `from` and `to` exactly from `python3 -m social.psalm_plan D`: `{"kind":"psalm","mood":"dawn","psalm":{"name":"Psalm 102","from":1,"to":11},"title":{"kicker":"A psalm to pray · Wednesday","title":"Psalm 102","subtitle":"Bless the Lord, O my soul"},"end":{"quote":"a short line from these verses, word for word"},"footer":"orthodoxdaily.net · Septuagint (LXX2012)"}`. If the plan says the Psalter is missing, stop and report it. When the plan prints a `part` ("1 of 2"), make the kicker "A psalm to pray · Part 1 of 2", and say in the caption that the psalm continues (or concludes) next Wednesday.
- Vespers (Saturday, when `days/D.json` has a reading whose `source` is `Vespers`): the dark Vespers Reel. `N` is the index of the first Vespers reading: `{"kind":"vespers","style":"vespers","reading":{"index":N},"title":{"kicker":"Saturday evening","title":"Vespers","subtitle":"readings for November 14","translation":"Septuagint"},"end":{"quote":"one short line from the reading, word for word"},"footer":"orthodoxdaily.net"}`. The reference under the title ("Isaiah 63:15–64:5, 8–9") and the book names on each screen are filled in automatically, also for "Composite" readings. Use `"translation":"World English Bible"` if the Vespers reading is from the New Testament.
- Gospel (Saturday, when there are no Vespers readings): `{"kind":"gospel","mood":"dawn","reading":{"index":N},"title":{"kicker":"The Gospel · Saturday, October 24","title":"Luke 7:1–10","subtitle":"a short theme"},"end":{"quote":"one line from the reading, word for word"},"footer":"orthodoxdaily.net · World English Bible"}`.
- `title.title` must fit on one line: shorten long titles ("Wisdom 3:1–9"). Add `"size": 140` to `title` for titles over 12 characters.
- Voice-over: the Reel is read aloud by Kokoro (voice and speed in `config.json` `reel_audio`), screen by screen, with an opening line and a closing line. The defaults are: psalm "Psalm 102." (or "Psalm 118, continued." for later parts) and, after the whole psalm or its last part, "Glory to the Father, and to the Son, and to the Holy Spirit, now and ever, and unto ages of ages. Amen."; Gospel "The reading from the Holy Gospel according to Saint Luke." and "Glory to Thee, O Lord, glory to Thee."; other readings "The reading from <book>." with no closing. Add `"voice": {"intro": "...", "closing": "..."}` to the Reel only when the default would sound wrong, using the Church's usual forms: "The reading from the Epistle of Saint Paul to the Colossians.", "The reading from the Prophecy of Isaiah.", "The reading from the Wisdom of Solomon." (empty `closing` means none).

**Accents**: `feast` (Feasts of the Lord, Nativity, Pascha), `theotokos`, `martyr`, `lent` (Great Lent, Holy Week), `pentecost`, `ordinary` (ordinary days, memorial Saturdays). One per post.

**Voice** (see the design system): calm, reverent, plain. Liturgically exact; always name the calendar ("New Calendar"). Fasting stated simply with no rules lectures. Never polemical. No emoji.

**Captions**: first line under 125 characters and says what the post is; two to four short paragraphs; end with "Full day at the link in our bio." and three to five hashtags from #OrthodoxChristian #OrthodoxChurch #SaintOfTheDay #GospelOfTheDay #DailyPrayer #Psalms #Scripture #OrthodoxFeasts. Quote Scripture only word for word from the reading.

Never invent facts. If a saint's life or a feast's practice is uncertain, say less.

## 3. Build and check

```
python3 -m social.build D
```

This renders `posts/D/` (JPEGs, `reel-cover.jpg`, `post.json`, `preview.jpg`) in under a minute. It does not make the Reel video: after you push, the *Add voice and music to the Reel* workflow reads it aloud, adds the music, renders `reel.mp4` onto the same branch and marks the pull request ready. Don't wait for it.

Then **look at every image** (open each JPEG, and `preview.jpg`). Fix and rebuild if text is cut off, a name is wrong, a line is awkwardly broken, or the calendar label is missing. Make sure `post.json` lists the expected items.

## 4. Open the pull request

```
git checkout -b posts/D
git add posts/D
git commit -m "Posts for <Weekday>, <Month> <day>"
git push -u origin posts/D
```

Open a pull request into `main` titled "Posts for <Weekday>, <Month> <day>" with GitHub's REST API (GraphQL, and so `gh pr create`, may not be available):

```
gh api repos/nikaptushkina/orthodox-daily-social/pulls -f base=main -f head=posts/D -f title="Posts for ..." -f body="$(cat body.md)"
```

On days with a Reel, add `-F draft=true`: the pull request stays a draft (it can't be merged by accident) until the workflow has added the voiced Reel, then becomes ready by itself.

Whenever the feed has `needs`, also add `-F draft=true` and put each need near the top of the body:
- icon: "**Icon needed for <saint>.** Reply in the Claude chat with the image, or on this pull request with `icon:` and a link."
- write-up: "**Write-up needed for <saint or feast>.** Reply in the Claude chat with the text (from a source you trust), or comment on this pull request with `write-up:` and the text; the slides are written only from it."
The pull request becomes ready to approve by itself once everything is in. Then finish with one line naming what's needed, e.g. "Needed for Monday's post: an icon and a write-up for St X. Reply here with them."

Use this body:

- `![preview](https://raw.githubusercontent.com/nikaptushkina/orthodox-daily-social/posts/D/posts/D/preview.jpg)`
- What is in it (Story, carousel or Reel) and today's commemoration in one line.
- Each caption in a quote block.
- On Reel days: "The Reel's voice and music are being added; this pull request becomes ready to approve in about 15 minutes, with a link to watch it."
- "Merge to approve: the Story posts right away and the feed post at its posting time (POSTING TIME). To change a caption, edit `posts/D/post.json` in this pull request before merging. To skip today, close the pull request." Replace POSTING TIME with that weekday's time from `config.json` `posting_times`, written like "2 pm Pacific".

Finish with one line for the person: the pull request link and what it contains. Then stop: don't schedule check-ins, reminders or follow-up tasks, and don't watch the pull request. GitHub's workflows handle everything after the merge, and the person can reply in this conversation if they need you.

## 5. If the person replies here with an icon or a write-up

The person may answer "Icon needed" in this conversation instead of on GitHub, by attaching an image. Then:

1. Check the attached image shows the right saint (an icon, mosaic or fresco of a person).
2. On the `posts/D` branch, save it as `posts/D/icon-upload.jpg`, commit ("Icon from the chat") and push.
3. Comment on the pull request, so the *Add an icon from a comment* workflow rebuilds the slides and marks the pull request ready:
   `gh api repos/nikaptushkina/orthodox-daily-social/issues/<number>/comments -f body="icon: https://github.com/nikaptushkina/orthodox-daily-social/raw/posts/D/posts/D/icon-upload.jpg"`
4. Reply with one line: the icon is being added and the pull request will be ready to merge in a few minutes.

A link sent in the chat usually can't be downloaded from here (most websites are blocked), so if the person sends a link rather than an image, post it as the `icon:` comment on the pull request instead; the workflow downloads it on GitHub.

**A write-up** (text the person pastes or attaches):

1. On the `posts/D` branch, write the missing `life` (saint) or `meaning` (feast) **only** from the person's text, in the same form as always. Remove `"write-up"` from `needs`.
2. Rebuild the images without touching a Reel: `python3 -m social.build D --stills`. Look at the slides.
3. Commit ("Write-up from the chat") and push.
4. If `needs` is now empty, comment `/ready` on the pull request (`gh api repos/nikaptushkina/orthodox-daily-social/issues/<number>/comments -f body="/ready"`); a workflow marks it ready to approve. If an icon is still needed, say so.
5. Reply with one line: what was updated, and whether anything is still needed.

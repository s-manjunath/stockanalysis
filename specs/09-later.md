# Later

Set aside on 14 Dec 2026 while planning YouTube ([08](08-youtube.md)). Raise the matching item when a request or a problem touches it. Prices and limits are as researched that day; check them again first.

## Other ways to get videos and words
Today: yt-dlp for both. It is free and needs no key, but it is unofficial: YouTube changes can break it (update it first) and heavy use can get the computer's address blocked.

| Option | For | For what it gives | Against |
|---|---|---|---|
| RSS feed per channel | Listing videos | Free, official, no key | Only about the latest 15; no words |
| YouTube Data API | Listing videos | Official, free daily quota | Needs a Google key. Its caption download works only for your own videos |
| Apify actor | Captions | Runs away from this computer, so no blocking here | Paid, about $0.10 to $8 per 1,000 videos; would break "only `fetching/` calls Apify" |
| Audio + Whisper | Words | Works without captions | Downloads audio; slow without a GPU; Hindi accuracy untested |
| Gemini with the video link | Words and picture | Also sees charts and on-screen text | A second provider and key; video pricing was preview pricing |

Raise when: a fetch is blocked, captions are often missing or wrong, or charts matter.

## Features
- Languages other than English and Hindi.
- Adding a single video link.
- Shorts.
- Back-testing channels like X handles (`action` and `horizon` are already stored).
- Topics and creator type from Hindi-script captions: the cue words, themes and company names are English, so Hindi captions in Devanagari are barely read (Hinglish and English are). Raise when many tracked videos are in Hindi script.

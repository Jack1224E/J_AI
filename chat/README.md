# Protocol Chat

A clean, Qwen-inspired web page called **Verity** that talks to NVIDIA NIM. **Every prompt**
is sent with the condensed protocol in [`protocol.md`](protocol.md) as a system
message, so all responses follow the verification/rigor rules from both protocol
files in this folder. Delivery is in a street-smart American Gen Z voice with
playful roasts of weak reasoning — short, conversational, and never profane,
explicit, or personal. The evidence standards and GRADE confidence stay strict.
A second system message supplies the authoritative current date and time on every
request so the model does not slip back into 2024 or treat future dates as facts.

The protocol also includes **domain source routing and expert-reasoning extraction**:
DSA questions are routed to LeetCode / NeetCode / cp-algorithms, recipes to
Serious Eats / America's Test Kitchen / King Arthur, programming to official docs
and accepted Stack Overflow answers, and so on. The model extracts the *reasoning
structure* of top human explanations and synthesizes a top-1% answer — never
plagiarizing wording. `search.py` runs `site:` queries for the best domain sources.

A crawler layer (`scraper.py`) turns those results into actual evidence instead
of trusting snippets. It fetches the top pages, removes navigation, ads, cookie
banners, related links and other boilerplate, keeps headings, paragraphs, lists,
code and tables, and extracts schema.org recipe/article data when present. The
cleaned text is stored in a local SQLite full-text index (`knowledge.db`) and the
model receives the passages that match the question, with URL and publication
date. Pages that could not be read are marked as snippet-only. If the available
results are thin, a neutral note goes to both the model and the UI and confidence
is lowered without labelling sources. The collapsed sources panel shows each
source's title, domain, and how many pages were actually read.

Answer length follows the prompt instead of being fixed: a one-line request stays
one line, while deep, comparative, or technical questions get a developed answer
with reasoning, examples, caveats, and citations. Search also runs a source-priority
layer: detected domains such as AI API pricing, high-stakes, academic, recipes, and
DSA get first-party and authority pages looked up first, and those pages are ranked
ahead of generic results before the crawler reads them.

The UI has a light/dark theme toggle in the header; the choice is saved locally.
Loading uses a CSS-only 3D orb in the status pill and above the live answer, with
subtle 3D depth on message entrances, cards, menus, and buttons. Source labels
stay neutral: the app never calls sources weak, strong, or tiered.

## Chat features

- **Message actions on hover:** copy any prompt or response, edit-and-resend a
  prompt (dropping later messages), and regenerate the latest response. Failed
  replies get a **Retry** action.
- **Code blocks** have their own Copy button, with a graceful fallback when the
  browser blocks the clipboard API.
- **Per-chat controls** on every sidebar row: a `⋯` menu with Rename, Pin /
  Unpin, and Delete. Pinned chats get their own section above Recent.
- **Top-right controls:** Share, chat options, and theme toggle. The thinking-mode
  selector lives at the top of the chat-options menu so it can never clip at any
  window width. Share uses the native share sheet when available and otherwise
  copies the conversation to the clipboard.
- **Chat search** in the sidebar matches titles and message text and shows a
  results list with pinned/recent sections collapsed.
- **Attachments:** images (PNG / JPEG / WebP / GIF) and PDFs can be attached with
  the paperclip, by drag/drop onto the composer, or by pasting an image. Up to 4
  files, 10 MB each. Images get thumbnails, PDFs get file cards. Text is pulled
  from images with `tesseract` and from PDFs with `pdftotext` when those system
  tools are installed; otherwise the file is attached and labeled as unread. If
  `NVIDIA_VISION_MODEL` is set, images are also sent to that model.
- **Surface treatment:** neutral light/dark layers, minimal borders, one accent
  ring on focus, a single merged Checks row for reasoning + sources, soft
  citation pills instead of raw `[1]` brackets, and a floating composer with a
  gradient scroll fade.
- **Jump to latest** appears when you scroll up during or after a long reply.
- **Prompt recall:** press ↑ in an empty composer to bring back your last prompt.
- **Keyboard:** `Ctrl/Cmd+K` starts a new chat; `Esc` stops generation or closes
  the menu. Message text stays selectable, and copy actions are always available
  on touch layouts.

## Run

```bash
cd chat
python3 server.py
```

Open <http://127.0.0.1:8000>. The server itself uses only the Python standard
library. `beautifulsoup4` + `lxml` give the best page extraction; without them a
built-in standard-library extractor takes over. `pdftotext` enables web PDF
reading, and `tesseract` powers image attachment OCR. The API key is stored in
`chat/.env` and never leaves the server; the browser only talks to `localhost`.

## Configuration (`chat/.env`)

| Variable | Default | Meaning |
| --- | --- | --- |
| `NVIDIA_API_KEY` | — | Your NIM key (required) |
| `NVIDIA_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b` | Model ID |
| `NVIDIA_MAX_TOKENS` | `16384` | Max output tokens |
| `NVIDIA_REASONING_EFFORT` | `low` | `low` / `medium` / `high` |
| `NIM_FIRST_TOKEN_TIMEOUT` | `20` | Seconds to wait for the primary model before falling back |
| `NVIDIA_FALLBACK_MODELS` | Nemotron / Minimax | Comma-separated backup models |
| `NVIDIA_VISION_MODEL` | — | Optional NIM vision model for attached images (otherwise OCR is used) |
| `VERITY_KNOWLEDGE_DB` | `chat/knowledge.db` | SQLite file for crawled pages + full-text index |
| `HOST`, `PORT` | `127.0.0.1`, `8000` | Bind address |

## Verity Learn

`Learn` is a fifth mode (in the chat-options menu). It turns the chat into an
adaptive tutor: one concept at a time, Easy intuition → Mental model →
Mechanics → Application → Mastery. It never jumps depth until the learner
clears a check. A small lesson strip shows topic, depth, progress, and checks.

The tutor emits structured artifacts through a real NIM tool call, not raw HTML
in prose. `learning.py` validates the payload and keeps answer keys on the
server. Supported native artifacts are **MCQ**, **flashcard**, and a sandboxed
**visual** iframe for custom diagrams/simulations. When you answer, the browser
posts the choice to `/api/learn/artifact/<id>/submit`, updates shared lesson
state, and sends the result back into the conversation so the tutor pivots.

Images come from a dedicated Wikimedia Commons / Openverse retrieval pipeline
(`image_search.py`) with title relevance filtering, attribution, and a same-origin
proxy at `/api/image` so hotlink blockers don’t break the UI. The model never
invents image URLs.

## Thinking modes

The header dropdown chooses **Low / Medium / High / Max** (default High, saved
in local storage). Low gives a fast casual answer with light checks; Medium
applies the core verification rules selectively; High applies the full protocol;
Max applies every rule without exception. Lower modes relax the deep provenance,
DAMA-DMBOK, and engineering checks. `reasoning_effort` is mapped to low/medium/
high (Max uses high). Web search is always on in every mode.

## Web perception layer

Live search is always on, but it is now only the **discovery** step. Every top
result is fetched and read by the crawler:

- **Discovery:** SearXNG (if `SEARXNG_URL` is set), DuckDuckGo HTML with rotating
  desktop UAs, Bing through Jina Reader, plain Bing HTML, DuckDuckGo instant
  answers, and Wikipedia all run **in parallel** with a hard time budget. One
  blocked backend can no longer freeze the chat.
- **Crawl:** direct HTTP fetch, with Jina Reader as a fallback for pages that
  return 403/429, serve a bot challenge, or need JavaScript. PDFs are read with
  `pdftotext`. A pasted URL in the prompt is crawled immediately and ranked first.
- **Extract:** scripts, styles, nav, ads, cookie/consent boxes, newsletters,
  related links and comments are removed. Article text, headings, lists, code,
  tables and recipe JSON-LD stay. Two parsers: BeautifulSoup/lxml, then a
  stdlib-only fallback.
- **Distill:** paragraphs are chunked and scored against the question, so the
  model gets the relevant passages instead of the first 2 KB of the page.
- **Follow links:** every crawled page contributes its in-content links to a
  stored link frontier. In High / Max / Learn modes, when search is thin or the
  question is academic/high-stakes, Verity follows up to two relevant links one
  hop deeper, with its own time budget.
- **Model-driven tools:** in High / Max the model can call `read_url`,
  `search_knowledge`, or `refresh_source` when it needs another page or an older
  saved source. The server executes the tool, adds the new pages to the citation
  list, and gives the model bounded follow-up rounds to finish the answer. If
  the model writes tool calls as raw `<tool_call>` text instead of structured
  deltas, the stream parser converts or strips them so no markup ever reaches
  the chat.
- **Remember:** pages, extracted text, and the link graph go into `knowledge.db`
  (SQLite with FTS5). Fresh pages are reused for 24 hours; if live search fails,
  the model falls back to pages Verity has already read. Sitemaps, RSS/Atom
  feeds, and stored links can seed the crawler from a single domain with
  `--discover`.
- **Stay polite:** robots.txt is honoured, each host gets at most one request per
  second, responses are capped at 4 MB, and every batch has a deadline.

All page text is handed to the model as **untrusted evidence**, never as
instructions. The UI renders sources as a collapsed "N sources · M read" row
above the answer, with `[1]`, `[2]` citation pills.

The crawler also works from the terminal:

```bash
python3 scraper.py https://example.com/article "what does it claim"
python3 scraper.py --discover https://example.com "topic to follow"
python3 scraper.py --search "previous research topic"
python3 scraper.py --stats
```

Nemotron Ultra 550B is now the default model. If the primary model does not
produce a token within `NIM_FIRST_TOKEN_TIMEOUT` seconds, the server retries
with the first fallback model and marks the reply with the model actually used.
Kimi K3.1 was the earlier default but its endpoint hung without returning a
token; change `NVIDIA_MODEL` if you ever want to try it again.

## Files

- `server.py` — static file server + streaming proxy to NIM; injects the protocol.
- `scraper.py` — crawler, readability extraction, SQLite FTS knowledge store.
- `agent.py` — research tools the model can call during an answer.
- `search.py` — parallel discovery backends, domain routing, relevance ranking.
- `knowledge.db` — created at runtime; crawled page text and full-text index.
- `protocol.md` — the compressed, always-on protocol (edit this to change behavior).
- `static/` — the single-page UI.
- `../Researching Protocol/*.md` — original protocols the summary was derived from.

Chats are kept in the browser's local storage. Streaming, stop, Markdown output,
message actions, pinning, per-chat menus, sharing, search, exports, and multiple
chats are supported. The interface is a refreshed, product-style light/dark UI
with pinned/recent sections, chat metadata, polished menus, and responsive layout.

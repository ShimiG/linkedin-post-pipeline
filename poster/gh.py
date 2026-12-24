"""GitHub issues as the review board and the system of record (no database). The bot only commits post images (to their own branch) and saved examples."""
import base64
import json
import os
import re
import subprocess
import urllib.parse
from datetime import datetime

from .http import HttpError, request

API = "https://api.github.com"
POST_START, POST_END = "<!-- post:start -->", "<!-- post:end -->"          # single-language drafts (older issues)
HE_START, HE_END = "<!-- post-he:start -->", "<!-- post-he:end -->"       # translation, published first
EN_START, EN_END = "<!-- post-en:start -->", "<!-- post-en:end -->"
SECTION_START, SECTION_END = "<!-- post-section:start -->", "<!-- post-section:end -->"  # wraps the blocks + headings
META_RE = re.compile(r"<!-- meta: (\{.*?\}) -->", re.S)
PUBLISH_AT_RE = re.compile(r"\n*<!-- publish-at: (\S+)(?: (he|en|both))? -->")  # set by /schedule, read by poster.scheduled; one per version
PUBLISHED_RE = re.compile(r"\n*<!-- published: (\{.*?\}) -->")               # when each version went out: {"en": iso, ...}
IMG_START, IMG_END = "<!-- post-image:start -->", "<!-- post-image:end -->"  # the image shown on the issue and posted
IMAGE_RE = re.compile(r"<!-- image: (\{.*?\}) -->", re.S)
SCHEDULED_WORKFLOW = "scheduled.yml"
LABELS = {
    "draft": ("0e8a16", "A post draft waiting for /approve, /schedule, /reject or /rewrite"),
    "topic": ("1d76db", "A post idea you queued; drafted before automatic topics"),
    "published": ("5319e7", "Posted to LinkedIn"),
    "published-he": ("5319e7", "The Hebrew version is posted"),
    "published-en": ("5319e7", "The English version is posted"),
    "simulated": ("c5def5", "Approved in simulated mode, nothing was posted"),
    "scheduled": ("bfd4f2", "Approved for later: published at the time given to /schedule"),
    "rejected": ("b60205", "Rejected, never posted; the source may be drafted again after the cooldown"),
    "blocked": ("000000", "This story, Wikipedia article or event is never drafted again (/unblock to undo)"),
    "blocked-site": ("3f3f3f", "Stories from this website are never drafted again (/unblock to undo)"),
    "token-expiry": ("fbca04", "LinkedIn token needs renewing"),
    "example": ("d4c5f9", "A post you like: saved to examples/ as a writing example"),
}


def repo():
    r = os.environ.get("GITHUB_REPOSITORY")
    if r:
        return r
    url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(\.git)?$", url)
    if not m:
        raise SystemExit("set GITHUB_REPOSITORY=owner/name")
    return m.group(1)


def _token():
    t = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not t:
        t = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    if not t:
        raise SystemExit("no GitHub token: set GITHUB_TOKEN or log in with gh")
    return t


def call(method, path, body=None):
    headers = {"Authorization": f"Bearer {_token()}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    return request(method, f"{API}/repos/{repo()}{path}", headers=headers, body=body)[2]


def ensure_labels():
    existing = {l["name"] for l in call("GET", "/labels?per_page=100")}
    for name, (color, desc) in LABELS.items():
        if name not in existing:
            try:
                call("POST", "/labels", {"name": name, "color": color, "description": desc})
            except HttpError as e:
                if e.status != 422:  # 422 = already exists (race)
                    raise


def issues(label, state="all"):
    out, page = [], 1
    while True:
        batch = call("GET", f"/issues?labels={urllib.parse.quote(label)}&state={state}&per_page=100&page={page}&sort=created&direction=desc")
        out += [i for i in batch if "pull_request" not in i]
        if len(batch) < 100:
            return out
        page += 1


def create_issue(title, body, labels):
    return call("POST", "/issues", {"title": title[:250], "body": body, "labels": labels})


def update_issue(number, **fields):
    return call("PATCH", f"/issues/{number}", fields)


def comment(number, body):
    return call("POST", f"/issues/{number}/comments", {"body": body})


def add_labels(number, labels):
    return call("POST", f"/issues/{number}/labels", {"labels": labels})


def remove_label(number, label):
    try:
        call("DELETE", f"/issues/{number}/labels/{urllib.parse.quote(label)}")
    except HttpError as e:
        if e.status != 404:
            raise


def put_file(path, text, message, branch=None):
    """Create a file on the default branch through the Contents API (no checkout or git push needed)."""
    return put_bytes(path, text.encode(), message, branch)


def put_bytes(path, data, message, branch=None):
    body = {"message": message, "content": base64.b64encode(data).decode()}
    if branch:
        body["branch"] = branch
    return call("PUT", f"/contents/{urllib.parse.quote(path)}", body)


def ensure_branch(name):
    """Create `name` from the default branch if it does not exist yet (post images live there, away from main)."""
    try:
        call("GET", f"/git/ref/heads/{urllib.parse.quote(name)}")
        return
    except HttpError as e:
        if e.status != 404:
            raise
    default = call("GET", "")["default_branch"]
    sha = call("GET", f"/git/ref/heads/{urllib.parse.quote(default)}")["object"]["sha"]
    try:
        call("POST", "/git/refs", {"ref": f"refs/heads/{name}", "sha": sha})
    except HttpError as e:
        if e.status != 422:  # 422 = created meanwhile
            raise


def raw_file(path, ref):
    """A file's bytes from the repo (private repos included)."""
    headers = {"Authorization": f"Bearer {_token()}", "Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"}
    url = f"{API}/repos/{repo()}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(ref)}"
    return request("GET", url, headers=headers, binary=True, timeout=60)[2]


def file_url(path, ref):
    """A link that shows the image in issues to anyone who can see the repo."""
    return f"https://github.com/{repo()}/blob/{urllib.parse.quote(ref)}/{urllib.parse.quote(path)}?raw=true"


def close(number, reason="completed"):
    return update_issue(number, state="closed", state_reason=reason)


def set_workflow(name, enabled):
    """Switch a workflow on or off (needs `actions: write`). The scheduled publisher only runs while a post is waiting."""
    return call("PUT", f"/actions/workflows/{name}/{'enable' if enabled else 'disable'}")


# --------------------------------------------------------------------------- issue body <-> data
def parse_meta(body):
    m = META_RE.search(body or "")
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return {}


def schedules(body):
    """{version: aware datetime} for every scheduled version ("he", "en", or "both" = one post with both)."""
    out = {}
    for m in PUBLISH_AT_RE.finditer(body or ""):
        try:
            when = datetime.fromisoformat(m.group(1))
        except ValueError:
            continue
        if when.tzinfo:
            out[m.group(2) or "both"] = when
    return out


def publish_at(body, lang=None):
    """The time a version is scheduled for (the earliest of them when `lang` is None), or None."""
    s = schedules(body)
    if lang:
        return s.get(lang)
    return min(s.values()) if s else None


def with_publish_at(body, when, lang=None):
    """The issue body with the schedule of `lang` set to `when` (removed when `when` is None).
    `lang` None replaces every schedule (with one for both versions)."""
    entries = {} if lang is None else schedules(body)
    if when:
        entries[lang or "both"] = when
    else:
        entries.pop(lang, None)
    body = PUBLISH_AT_RE.sub("", body or "").rstrip()
    for l, w in sorted(entries.items(), key=lambda e: e[1]):
        body += f"\n\n<!-- publish-at: {w.isoformat(timespec='minutes')} {l} -->"
    return body


def published_times(body):
    """{version: aware datetime} for the versions already posted from this draft."""
    m = PUBLISHED_RE.search(body or "")
    try:
        raw = json.loads(m.group(1)) if m else {}
        return {k: datetime.fromisoformat(v) for k, v in raw.items()}
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError):
        return {}


def with_published(body, lang, when):
    times = {k: v.isoformat(timespec="minutes") for k, v in published_times(body).items()}
    times[lang] = when.isoformat(timespec="minutes")
    return PUBLISHED_RE.sub("", body or "").rstrip() + f"\n\n<!-- published: {json.dumps(times)} -->"


def _between(body, start, end):
    if start not in body or end not in body:
        return None
    return body.split(start, 1)[1].split(end, 1)[0].strip().replace("\r\n", "\n")


def parse_parts(body):
    """(translation, english) from a draft issue. Older single-block issues return ("", text)."""
    body = body or ""
    en = _between(body, EN_START, EN_END)
    if en is not None:
        return _between(body, HE_START, HE_END) or "", en
    return "", _between(body, POST_START, POST_END) or ""


def post_section(he, en, separate=False):
    """The editable post area of an issue: Hebrew block (if any) then English block, wrapped so it can be swapped whole."""
    if he and separate:
        inner = (f"_Hebrew post (**`/approve hebrew`**): headline, then the text:_\n\n{HE_START}\n{he}\n{HE_END}\n\n"
                 f"_English post (**`/approve english`**):_\n\n{EN_START}\n{en}\n{EN_END}")
    elif he:
        inner = (f"_Part 1, exactly as posted (headline, \"English below\" line, Hebrew text):_\n\n{HE_START}\n{he}\n{HE_END}\n\n"
                 f"_Part 2, posted after a separator line:_\n\n{EN_START}\n{en}\n{EN_END}")
    else:
        inner = f"{EN_START}\n{en}\n{EN_END}"
    return f"{SECTION_START}\n{inner}\n{SECTION_END}"


def parse_image(body):
    """The draft's image info ({kind, path, branch, alt, prompt, credit}), or {} when it has none."""
    m = IMAGE_RE.search(body or "")
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return {}


def image_section(info):
    """The image block of an issue. `info` None means the draft has no image block at all (older drafts)."""
    kind = (info or {}).get("kind") or "none"
    if kind == "none":
        inner = "**Image:** none, the post goes out as text only. **`/image`** adds a card, **`/image ai`** an AI illustration, **`/image photo`** a photo of the person it is about."
    else:
        what = {"card": "branded card", "photo": "a real photo, from Wikimedia Commons"}.get(kind, "AI illustration")
        inner = (f"**Image** ({what}), posted with the text:\n\n"
                 f"<img src=\"{file_url(info['path'], info['branch'])}\" width=\"420\" alt=\"post image\">")
        if info.get("prompt"):
            inner += f"\n\n<details><summary>Image prompt</summary>\n\n{info['prompt']}\n\n</details>"
        if info.get("credit"):
            inner += f"\n\n_{info['credit']}_"
        if kind == "card":
            inner += "\n\n_The card shows the headline and first paragraph. Edited them by hand? **`/image card`** redraws it._"
        inner += ("\n\n**`/image`** makes a new one, **`/image card`**, **`/image ai`** or **`/image photo`** (posts about a person) switches the type, "
                  "**`/image none`** posts without an image.")
    data = json.dumps(info or {"kind": "none"}, ensure_ascii=False).replace("-->", "--&gt;")
    return f"{IMG_START}\n{inner}\n<!-- image: {data} -->\n{IMG_END}"


def replace_image(body, info):
    """The issue body with its image block swapped (or added after the post, for drafts made before images)."""
    body = body or ""
    if IMG_START in body and IMG_END in body:
        a, rest = body.split(IMG_START, 1)
        _, b = rest.split(IMG_END, 1)
        return f"{a}{image_section(info)}{b}"
    if SECTION_END in body:
        a, b = body.split(SECTION_END, 1)
        return f"{a}{SECTION_END}\n\n{image_section(info)}{b}"
    raise ValueError("no post markers in the issue body")


def render_draft(topic, news_items, draft, extra_warnings=(), image=None, separate=False):
    kind_label = {"news": "AI news", "fact": "Coding fact", "onthisday": "On this day", "queued": "Your topic",
                  "project": "Your project"}[topic["kind"]]
    src = topic.get("source_url")
    head = [f"**{kind_label}**", f"model `{draft.model}` (attempt {draft.attempt})", f"{draft.words} words (English)"]
    if draft.post_text_he:
        head.append(f"translated by `{draft.translation_model}`")
    lines = [" · ".join(head), ""]
    if src:
        lines += [f"**Source:** [{topic['title']}]({src})" + (f" · [HN discussion]({topic['discussion_url']})" if topic.get("discussion_url") else ""), ""]
    lines += ["The post. The notes in _italics_ are only for you; everything between the markers is posted. Edit it by hand if you like:", "",
              post_section(draft.post_text_he, draft.post_text, separate and bool(draft.post_text_he)), ""]
    if image is not None:
        lines += [image_section(image), ""]
    warnings = list(draft.warnings) + list(extra_warnings)
    if warnings:
        lines += ["> [!WARNING]", "> **Review notes**"] + [f"> - {w}" for w in warnings] + [""]
    if draft.facts_used:
        lines += ["<details><summary>Facts used</summary>", ""] + [f"- {f}" for f in draft.facts_used] + ["", "</details>", ""]
    if src:
        lines += [f"**Source link for the first comment:** {src} (after `/approve`, the bot tells you where to paste it)", ""]
    if separate and draft.post_text_he:
        first = ("Reply with **`/approve hebrew`** or **`/approve english`** to publish that version now, "
                 "**`/schedule hebrew next`** (or `english`) for its next good time slot, **`/schedule hebrew dd/mm/yyyy HH:MM`** for a time of your own, ")
    else:
        first = "Reply with **`/approve`** to publish, **`/schedule dd/mm/yyyy HH:MM`** to publish at that time, "
    lines += ["---", first + "**`/reject`** to drop this post, **`/block`** to drop it and never use this source again"
              + (" (**`/block site`** for the whole website)" if topic["kind"] == "news" else "")
              + ", or **`/rewrite <what to change>`** for an AI rewrite"
              + (" (the English is rewritten, then translated again)." if draft.post_text_he else "."), ""]
    meta = {"kind": topic["kind"], "topic": topic, "news": news_items}
    lines.append(f"<!-- meta: {json.dumps(meta, ensure_ascii=False).replace('-->', '--&gt;')} -->")
    return "\n".join(lines)


def replace_parts(body, he, en, separate=False):
    """Swap in new text, keeping everything else. Converts an older single-block issue to the new layout."""
    for start, end in ((SECTION_START, SECTION_END), (POST_START, POST_END)):
        if start in body and end in body:
            a, rest = body.split(start, 1)
            _, b = rest.split(end, 1)
            return f"{a}{post_section(he, en, separate)}{b}"
    raise ValueError("no post markers in the issue body")

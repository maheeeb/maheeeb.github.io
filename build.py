#!/usr/bin/env python3
"""Build the static parts of the site.

Right now that means one page: blog/index.html, a newest-first listing of
everything in content/blog/*.md.

Posts are named YYYY-MM-DD-slug.md. The date comes from that prefix, the
title from the first "# " heading, and the excerpt from the first paragraph
of prose after the title.

Standard library only -- run it with `python3 build.py` and commit the output.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content" / "blog"
TEMPLATES = ROOT / "templates"
OUTPUT = ROOT / "blog" / "index.html"

FILENAME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-(.+)$")
TITLE = re.compile(r"^#\s+(.+)$")
SLOT = re.compile(r"\{\{(\w+)\}\}")

# Inline markdown we flatten to plain text for titles and excerpts. Applied in
# order, so images lose their alt text to the link rule if they go second.
INLINE = [
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"`([^`]+)`"), r"\1"),
    (re.compile(r"\*\*([^*]+)\*\*"), r"\1"),
    (re.compile(r"__([^_]+)__"), r"\1"),
    (re.compile(r"\*([^*]+)\*"), r"\1"),
    (re.compile(r"(?<!\w)_([^_]+)_(?!\w)"), r"\1"),
]


class Post:
    def __init__(self, date: dt.date, slug: str, title: str, excerpt: str):
        self.date = date
        self.slug = slug
        self.title = title
        self.excerpt = excerpt

    @property
    def human_date(self) -> str:
        # Spelled out rather than strftime("%-d") -- that flag isn't portable.
        return f"{self.date:%B} {self.date.day}, {self.date.year}"


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def flatten(text: str) -> str:
    for pattern, replacement in INLINE:
        text = pattern.sub(replacement, text)
    return text.strip()


def strip_front_matter(lines: list[str]) -> list[str]:
    """Drop a leading --- ... --- block if the file has one."""
    if not lines or lines[0].strip() != "---":
        return lines
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return lines[i + 1 :]
    return lines


def first_paragraph(lines: list[str]) -> str:
    """First run of consecutive prose lines, skipping structural markdown.

    Headings, fenced code, blockquotes, lists and horizontal rules are passed
    over so the excerpt is always a sentence, not a bullet or a code fence.
    """
    paragraph: list[str] = []
    in_fence = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        if not stripped:
            if paragraph:
                break
            continue

        structural = (
            stripped.startswith("#")
            or stripped.startswith(">")
            or stripped.startswith(("- ", "* ", "+ "))
            or re.match(r"^\d+\.\s", stripped)
            or re.match(r"^([-*_])\1{2,}$", stripped)
            or stripped.startswith("|")
        )
        if structural:
            if paragraph:
                break
            continue

        paragraph.append(stripped)

    return flatten(" ".join(paragraph))


def parse_post(path: Path) -> Post | None:
    match = FILENAME.match(path.stem)
    if not match:
        warn(f"{path.name}: filename is not YYYY-MM-DD-slug.md, skipping")
        return None

    year, month, day, slug = match.groups()
    try:
        date = dt.date(int(year), int(month), int(day))
    except ValueError as exc:
        warn(f"{path.name}: bad date in filename ({exc}), skipping")
        return None

    lines = strip_front_matter(path.read_text(encoding="utf-8").splitlines())

    title = None
    body_start = 0
    for i, line in enumerate(lines):
        found = TITLE.match(line.strip())
        if found:
            title = flatten(found.group(1))
            body_start = i + 1
            break

    if not title:
        warn(f"{path.name}: no '# Title' heading found, skipping")
        return None

    excerpt = first_paragraph(lines[body_start:])
    if not excerpt:
        warn(f"{path.name}: no paragraph after the title, excerpt will be empty")

    return Post(date, slug, title, excerpt)


def render_template(name: str, **slots: str) -> str:
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for key, value in slots.items():
        text = text.replace("{{" + key + "}}", value)

    unfilled = SLOT.search(text)
    if unfilled:
        raise SystemExit(f"error: {name} has an unfilled slot {unfilled.group(0)}")
    return text


def render_card(post: Post) -> str:
    # Titles are deliberately not links yet -- per-post pages aren't generated,
    # so linking them would produce dead hrefs.
    parts = [
        '                <article class="post-card">',
        f"                    <h3>{html.escape(post.title)}</h3>",
        f'                    <p class="meta"><time datetime="{post.date.isoformat()}">'
        f"{post.human_date}</time></p>",
    ]
    if post.excerpt:
        parts.append(f'                    <p class="abstract">{html.escape(post.excerpt)}</p>')
    parts.append("                </article>")
    return "\n".join(parts)


def build_blog_index() -> int:
    if not CONTENT.is_dir():
        raise SystemExit(f"error: no content directory at {CONTENT.relative_to(ROOT)}")

    posts = [post for post in map(parse_post, sorted(CONTENT.glob("*.md"))) if post]
    # Newest first; slug breaks ties so same-day posts keep a stable order.
    posts.sort(key=lambda post: (post.date, post.slug), reverse=True)

    if posts:
        cards = "\n\n".join(render_card(post) for post in posts)
    else:
        cards = '                <p class="abstract">No posts yet.</p>'

    today = dt.date.today()
    page = (
        render_template("header.html", title="Blog - Indra Mahib", root="../")
        + f"""
    <main class="container">
        <section id="blog">
            <h2>Blog</h2>
            <div class="content">
{cards}
            </div>
        </section>
    </main>

"""
        + render_template(
            "footer.html",
            year=str(today.year),
            updated=f"{today:%B %Y}",
        )
    )

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(page, encoding="utf-8")
    return len(posts)


def main() -> None:
    count = build_blog_index()
    print(f"wrote {OUTPUT.relative_to(ROOT)} ({count} post{'' if count == 1 else 's'})")


if __name__ == "__main__":
    main()

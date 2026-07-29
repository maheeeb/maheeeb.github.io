#!/usr/bin/env python3
"""Static site builder.

Renders Markdown in content/ into HTML at the repo root:

    content/index.md                  -> index.html
    content/blog/YYYYMMDD-slug.md     -> blog/slug.html
                                      -> blog/index.html  (generated listing)

Frontmatter is optional. By default everything is derived from the filename and
the document itself:

    date    <- the YYYYMMDD prefix of the filename
    slug    <- the rest of the filename
    title   <- the first Markdown heading, falling back to the slug
    excerpt <- the first paragraph after that heading

A leading ``---`` block, if present, is stripped rather than rendered; its
``title`` and ``description`` keys take precedence over the derived values.
"""

from __future__ import annotations

import html
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

try:
    import markdown
except ImportError:  # pragma: no cover
    sys.exit("markdown is not installed. Run: pip install -r requirements.txt")

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
BLOG_SRC = CONTENT / "blog"
BLOG_OUT = ROOT / "blog"
TEMPLATES = ROOT / "templates"

SITE_NAME = "Indra Mahib"
SITE_DESCRIPTION = "Notes on statistics, data science, and whatever else."

MD_EXTENSIONS = ["extra", "sane_lists", "smarty", "toc"]

# YYYYMMDD-slug.md
POST_FILENAME = re.compile(r"^(?P<date>\d{8})-(?P<slug>[A-Za-z0-9._-]+)\.md$")

# An optional leading ---\n...\n--- block.
FRONT_MATTER = re.compile(r"\A---[ \t]*\r?\n(?P<meta>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def split_front_matter(md_text: str) -> tuple[dict[str, str], str]:
    """Strip an optional leading ``---`` block, returning (metadata, body).

    Posts written before the naming convention settled carry one, and leaving
    it in the document renders it as body text.
    """
    match = FRONT_MATTER.match(md_text)
    if not match:
        return {}, md_text
    meta: dict[str, str] = {}
    for line in match.group("meta").splitlines():
        if ":" not in line or not line.strip():
            continue
        key, value = line.split(":", 1)
        meta[key.strip().lower()] = value.strip().strip("\"'")
    return meta, md_text[match.end() :]


# --------------------------------------------------------------------------
# templating
# --------------------------------------------------------------------------


def render_template(name: str, **values: str) -> str:
    """Fill {{placeholder}} slots in a template file."""
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{%s}}" % key, value)
    return text


def page(body: str, *, title: str, description: str, depth: int) -> str:
    """Wrap a rendered body in the shared header/footer.

    ``depth`` is how many directories deep the output file sits, so links in
    the templates can be made relative (works on GitHub Pages project sites
    and from the local filesystem alike).
    """
    base = "../" * depth
    header = render_template(
        "header.html",
        title=html.escape(title),
        description=html.escape(description),
        site_name=html.escape(SITE_NAME),
        base=base,
    )
    footer = render_template(
        "footer.html",
        year=str(date.today().year),
        site_name=html.escape(SITE_NAME),
        base=base,
    )
    return header + body.rstrip("\n") + "\n" + footer


# --------------------------------------------------------------------------
# markdown -> metadata
# --------------------------------------------------------------------------

ATX_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(?P<text>.+?)\s*#*\s*$")
H2_HEADING = re.compile(r"^\s{0,3}##\s+(?P<text>.+?)\s*#*\s*$")
H3_HEADING = re.compile(r"^\s{0,3}###\s+(?P<text>.+?)\s*#*\s*$")
SETEXT_UNDERLINE = re.compile(r"^\s{0,3}(=+|-+)\s*$")
INLINE_MARKUP = re.compile(
    r"!\[[^\]]*\]\([^)]*\)"          # images
    r"|\[(?P<link>[^\]]*)\]\([^)]*\)"  # links -> keep the text
    r"|[*_`~]+"                       # emphasis / code ticks
)


def strip_inline(text: str) -> str:
    """Reduce inline Markdown to readable plain text."""
    text = INLINE_MARKUP.sub(lambda m: m.group("link") or "", text)
    return re.sub(r"\s+", " ", text).strip()


def split_blocks(md_text: str) -> list[list[str]]:
    """Split Markdown into blank-line separated blocks of lines."""
    blocks: list[list[str]] = []
    current: list[str] = []
    in_fence = False
    for line in md_text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        if not line.strip() and not in_fence:
            if current:
                blocks.append(current)
                current = []
            continue
        current.append(line)
    if current:
        blocks.append(current)
    return blocks


def extract_title(md_text: str) -> tuple[str | None, str]:
    """Return (title, markdown-without-that-title).

    Recognises both ``# Title`` and the setext ``Title\\n=====`` form. Only the
    first heading is consumed; everything else is left untouched.
    """
    lines = md_text.splitlines()
    in_fence = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip():
            continue

        atx = ATX_HEADING.match(line)
        if atx:
            rest = lines[:i] + lines[i + 1 :]
            return strip_inline(atx.group("text")), "\n".join(rest)

        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if SETEXT_UNDERLINE.match(nxt):
            rest = lines[:i] + lines[i + 2 :]
            return strip_inline(line), "\n".join(rest)

        # First real content is not a heading -> no title to take.
        break
    return None, md_text


def extract_excerpt(md_text: str, limit: int = 200) -> str:
    """First prose paragraph, flattened and truncated on a word boundary."""
    for block in split_blocks(md_text):
        first = block[0].lstrip()
        if first.startswith(("#", ">", "-", "*", "+", "|", "```", "~~~")):
            continue
        if re.match(r"^\d+\.\s", first):
            continue
        text = strip_inline(" ".join(line.strip() for line in block))
        if not text:
            continue
        if len(text) <= limit:
            return text
        return text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"
    return ""


def slug_to_title(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").strip().capitalize()


def to_html(md_text: str) -> str:
    return markdown.markdown(md_text, extensions=MD_EXTENSIONS, output_format="html5")


def indent(block: str, spaces: int = 8) -> str:
    """Indent HTML for readability, leaving preformatted blocks untouched.

    Whitespace inside <pre> is significant, so padding it would show up as
    stray indentation in every rendered code block.
    """
    pad = " " * spaces
    out: list[str] = []
    in_pre = False
    for line in block.splitlines():
        out.append(line if in_pre or not line.strip() else pad + line)
        opened, closed = line.count("<pre"), line.count("</pre>")
        if opened > closed:
            in_pre = True
        elif closed > opened:
            in_pre = False
    return "\n".join(out)


# --------------------------------------------------------------------------
# posts
# --------------------------------------------------------------------------


@dataclass
class Post:
    path: Path
    slug: str
    published: date
    title: str
    excerpt: str
    body_md: str

    @property
    def url(self) -> str:
        return f"{self.slug}.html"

    @property
    def iso_date(self) -> str:
        return self.published.isoformat()

    @property
    def human_date(self) -> str:
        return self.published.strftime("%B %-d, %Y")


def load_post(path: Path) -> Post | None:
    match = POST_FILENAME.match(path.name)
    if not match:
        print(f"  skip {path.name} (expected YYYYMMDD-slug.md)")
        return None
    try:
        published = datetime.strptime(match.group("date"), "%Y%m%d").date()
    except ValueError:
        print(f"  skip {path.name} (invalid date)")
        return None

    slug = match.group("slug")
    meta, raw = split_front_matter(path.read_text(encoding="utf-8"))
    title, body_md = extract_title(raw)
    return Post(
        path=path,
        slug=slug,
        published=published,
        title=meta.get("title") or title or slug_to_title(slug),
        excerpt=meta.get("description") or extract_excerpt(body_md),
        body_md=body_md,
    )


def load_posts() -> list[Post]:
    if not BLOG_SRC.is_dir():
        return []
    posts = [p for p in (load_post(f) for f in sorted(BLOG_SRC.glob("*.md"))) if p]
    posts.sort(key=lambda p: (p.published, p.slug), reverse=True)
    return posts


def write(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    print(f"  wrote {target.relative_to(ROOT)}")


def build_post(post: Post) -> None:
    article = (
        '<article class="post">\n'
        '    <header class="post-header">\n'
        f"        <h1>{html.escape(post.title)}</h1>\n"
        f'        <p class="meta"><time datetime="{post.iso_date}">{post.human_date}</time></p>\n'
        "    </header>\n"
        f"{indent(to_html(post.body_md), 4)}\n"
        "</article>\n"
    )
    write(
        BLOG_OUT / post.url,
        page(
            indent(article),
            title=f"{post.title} — {SITE_NAME}",
            description=post.excerpt or SITE_DESCRIPTION,
            depth=1,
        ),
    )


def build_blog_index(posts: list[Post]) -> None:
    intro_md = BLOG_SRC / "index.md"
    intro_html = ""
    heading = "Blog"
    if intro_md.is_file():
        meta, raw = split_front_matter(intro_md.read_text(encoding="utf-8"))
        title, body = extract_title(raw)
        heading = meta.get("title") or title or heading
        intro_html = to_html(body)

    parts = [f"<h1>{html.escape(heading)}</h1>"]
    if intro_html:
        parts.append(intro_html)

    if posts:
        parts.append('<ul class="post-list">')
        for post in posts:
            item = [
                "    <li>",
                f'        <h2><a href="{post.url}">{html.escape(post.title)}</a></h2>',
                f'        <p class="meta"><time datetime="{post.iso_date}">{post.human_date}</time></p>',
            ]
            if post.excerpt:
                item.append(f'        <p class="excerpt">{html.escape(post.excerpt)}</p>')
            item.append("    </li>")
            parts.append("\n".join(item))
        parts.append("</ul>")
    else:
        parts.append("<p>Nothing published yet.</p>")

    write(
        BLOG_OUT / "index.html",
        page(
            indent("\n".join(parts)),
            title=f"Blog — {SITE_NAME}",
            description=f"Writing by {SITE_NAME}.",
            depth=1,
        ),
    )


def split_sections(md_text: str) -> list[tuple[int, str | None, str]]:
    """Split Markdown at ## / ### headings into (level, heading, body) chunks.

    Level 0 is whatever precedes the first heading. Fenced code is skipped so a
    ``#`` comment inside a block is never mistaken for a heading.
    """
    chunks: list[tuple[int, str | None, list[str]]] = [(0, None, [])]
    in_fence = False
    for line in md_text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        if not in_fence:
            h3 = H3_HEADING.match(line)
            h2 = None if h3 else H2_HEADING.match(line)
            if h3 or h2:
                match = h3 or h2
                chunks.append((3 if h3 else 2, strip_inline(match.group("text")), []))
                continue
        chunks[-1][2].append(line)
    return [
        (level, heading, "\n".join(lines).strip())
        for level, heading, lines in chunks
        if heading is not None or "\n".join(lines).strip()
    ]


def render_home_body(body_md: str) -> str:
    """Render the homepage with ### entries grouped into cards.

    style.css defines a card system (.content panels holding .card articles);
    plain Markdown flow would render the same content as a wall of text.
    """
    parts: list[str] = []
    section_open = False

    for level, heading, body in split_sections(body_md):
        if level == 0:
            parts.append(f'<div class="hero">\n{to_html(body)}\n</div>')
            continue

        if level == 2:
            if section_open:
                parts.append("    </div>\n</section>")
            parts.append(f"<section>\n    <h2>{html.escape(heading or '')}</h2>")
            parts.append('    <div class="content">')
            section_open = True
            if body:
                parts.append(indent(to_html(body), 8))
            continue

        card = [f'        <article class="card">', f"            <h3>{html.escape(heading or '')}</h3>"]
        if body:
            card.append(indent(to_html(body), 12))
        card.append("        </article>")
        parts.append("\n".join(card))

    if section_open:
        parts.append("    </div>\n</section>")
    return "\n".join(parts)


def build_home() -> None:
    source = CONTENT / "index.md"
    if not source.is_file():
        print(f"  skip index.html ({source.relative_to(ROOT)} not found)")
        return
    meta, raw = split_front_matter(source.read_text(encoding="utf-8"))
    title, body = extract_title(raw)
    heading = meta.get("title") or title or SITE_NAME
    body_html = f"<h1>{html.escape(heading)}</h1>\n{render_home_body(body)}"
    write(
        ROOT / "index.html",
        page(
            indent(body_html),
            title=SITE_NAME,
            description=meta.get("description") or extract_excerpt(body) or SITE_DESCRIPTION,
            depth=0,
        ),
    )


def main() -> int:
    if not CONTENT.is_dir():
        print(f"No content/ directory at {ROOT} — nothing to build.")
        return 1
    print("Building site…")
    build_home()
    posts = load_posts()
    for post in posts:
        build_post(post)
    build_blog_index(posts)
    print(f"Done. {len(posts)} post(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Render the tutorial into a static site.

    pip install -r tools/requirements.txt
    python3 tools/build.py            # writes build/ (add --allow-broken while drafting)
    python3 -m http.server -d build   # then open http://localhost:8000

The build also checks the content: it fails on duplicate article slugs and on
info: links that point to an article that doesn't exist.
"""
import html
import re
import shutil
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build"
ASSETS = Path(__file__).resolve().parent / "assets"
HLJS = "https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0"
SITE = "systemsengineering.info"
REPO = "https://github.com/Balaji1202/systemsengineering.info"
TAGLINE = "Become a backend and systems engineer: how servers, databases and distributed systems really work, how to run them in production, and how to design them."

NUMBERED = re.compile(r"^(\d+)-(.+)$")


def numbered_dirs(path):
    dirs = [d for d in path.iterdir() if d.is_dir() and NUMBERED.match(d.name)]
    return sorted(dirs, key=lambda d: int(NUMBERED.match(d.name).group(1)))


def title_of(md_text, where):
    m = re.match(r"\s*# (.+)", md_text)
    if not m:
        sys.exit(f"{where}: must start with a '# Title' line")
    return m.group(1).strip(), md_text[m.end():].strip()


def read_task(task_dir):
    text = (task_dir / "task.md").read_text(encoding="utf-8")
    importance = None
    if "\n---\n" in text:
        meta, _, text = text.partition("\n---\n")
        m = re.search(r"importance:\s*(\d+)", meta)
        importance = int(m.group(1)) if m else None
    title, body = title_of(text, task_dir / "task.md")
    sol_file = task_dir / "solution.md"
    solution = sol_file.read_text(encoding="utf-8").strip() if sol_file.exists() else ""
    return {"title": title, "body": body, "solution": solution, "importance": importance}


def load():
    """Return parts: [{num, title, intro, sections: [{title, articles: [...]}]}]"""
    parts = {}
    for top in numbered_dirs(ROOT):
        if not (top / "index.md").exists():
            continue
        topnum = int(NUMBERED.match(top.name).group(1))
        top_title, top_intro = title_of((top / "index.md").read_text(encoding="utf-8"), top / "index.md")
        # Top-level folders 4 and up are grouped as Part 4, like javascript.info's additional articles
        key = min(topnum, 4)
        if key not in parts:
            parts[key] = {"num": key, "title": top_title if key < 4 else "Additional articles",
                          "intro": top_intro if key < 4 else
                          "Reference material: numbers to know, a glossary, and further reading.",
                          "sections": []}
        # A top-level folder either holds sections (Parts 1 and 2) or, like javascript.info's
        # additional-article folders, holds articles directly and is itself one section.
        holds_articles = any((d / "article.md").exists() for d in numbered_dirs(top))
        for sec in ([top] if holds_articles else numbered_dirs(top)):
            idx = sec / "index.md"
            sec_title = title_of(idx.read_text(encoding="utf-8"), idx)[0] if idx.exists() else sec.name
            section = {"title": sec_title, "articles": []}
            for art in numbered_dirs(sec):
                f = art / "article.md"
                if not f.exists():
                    continue
                text = f.read_text(encoding="utf-8")
                deep = False
                # Optional metadata before a '---' line, like a task's importance: "deep: true"
                # marks a deep dive that readers can skip.
                head, sep, rest = text.partition("\n---\n")
                if sep and not head.lstrip().startswith("#"):
                    deep = bool(re.search(r"^\s*deep:\s*true\s*$", head, re.M))
                    text = rest
                title, body = title_of(text, f)
                tasks = [read_task(t) for t in numbered_dirs(art) if (t / "task.md").exists()]
                section["articles"].append({"slug": NUMBERED.match(art.name).group(2), "title": title,
                                            "body": body, "tasks": tasks, "path": f.relative_to(ROOT),
                                            "deep": deep})
            if section["articles"]:
                parts[key]["sections"].append(section)
    return [parts[k] for k in sorted(parts)]


BROKEN = []
DEEP_BADGE = ' <span class="deep" title="Deep dive: optional, skip it and keep going">Deep dive</span>'
CALLOUT = re.compile(r'^```(smart|warn)(?: header="([^"]*)")?\n(.*?)\n```$', re.M | re.S)


def to_html(md_text, slugs, where):
    def callout(m):
        title = f'<p class="callout-title">{html.escape(m.group(2))}</p>' if m.group(2) else ""
        return f'<div class="callout {m.group(1)}" markdown="1">\n{title}\n\n{m.group(3)}\n\n</div>'

    def link(m):
        slug, anchor = m.group(1), m.group(2) or ""
        if slug not in slugs:
            BROKEN.append(f"{where}: info:{slug}")
        return f"]({slug}.html{anchor})"

    md_text = CALLOUT.sub(callout, md_text)
    md_text = re.sub(r"\]\(info:([a-z0-9-]+)(#[\w-]+)?\)", link, md_text)
    return markdown.markdown(md_text, extensions=["fenced_code", "tables", "md_in_html", "sane_lists", "toc"],
                             extension_configs={"toc": {"permalink": "#"}})


def page(title, body):
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(TAGLINE)}">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,400..800&family=JetBrains+Mono:wght@400;600&display=swap">
<link rel="stylesheet" href="style.css"></head>
<body>
<header class="top"><a class="brand" href="index.html">systemsengineering<b>.info</b></a><nav><a href="index.html">Contents</a></nav></header>
{body}
<script src="{HLJS}/highlight.min.js"></script>
<script>{{hljs.configure({{cssSelector:'pre code'}});hljs.highlightAll();}}</script>
</body></html>"""


def build():
    parts = load()
    flat = [(p, s, a) for p in parts for s in p["sections"] for a in s["articles"]]
    slugs = [a["slug"] for _, _, a in flat]
    dupes = sorted({s for s in slugs if slugs.count(s) > 1})
    if dupes:
        sys.exit(f"duplicate article slugs: {', '.join(dupes)}")
    slugset = set(slugs)

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copy(ASSETS / "style.css", OUT / "style.css")

    # Images live next to the article that uses them, like javascript.info, and are
    # referenced by file name: ![Architecture](url-shortener-architecture.svg).
    # They are served from one folder, so file names must be unique across the site.
    images = {}
    for img in sorted(ROOT.glob("[0-9]*/**/*")):
        if img.suffix.lower() in {".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            if img.name in images:
                sys.exit(f"duplicate image name: {img.name} ({images[img.name]} and {img})")
            images[img.name] = img
            shutil.copy(img, OUT / img.name)

    for p in parts:
        for si, s in enumerate(p["sections"], 1):
            s["num"] = f"{p['num']}.{si}"

    for i, (p, s, a) in enumerate(flat):
        side = "".join(
            f'<li{" class=current" if x is a else ""}><a href="{x["slug"]}.html">{html.escape(x["title"])}{DEEP_BADGE if x["deep"] else ""}</a></li>'
            for x in s["articles"])
        content = to_html(a["body"], slugset, a["path"])
        if a["tasks"]:
            content += '<section class="tasks"><h2 id="tasks">Tasks</h2>'
            for t in a["tasks"]:
                imp = f'<span class="importance">importance: {t["importance"]}</span>' if t["importance"] else ""
                content += f'<div class="task"><h3>{html.escape(t["title"])}{imp}</h3>'
                content += to_html(t["body"], slugset, a["path"])
                if t["solution"]:
                    content += "<details><summary>Solution</summary>" + to_html(t["solution"], slugset, a["path"]) + "</details>"
                content += "</div>"
            content += "</section>"
        pager = '<nav class="pager">'
        if i:
            prev = flat[i - 1][2]
            pager += f'<a class="prev" href="{prev["slug"]}.html"><small>← Previous</small>{html.escape(prev["title"])}</a>'
        if i + 1 < len(flat):
            nxt = flat[i + 1][2]
            pager += f'<a class="next" href="{nxt["slug"]}.html"><small>Next →</small>{html.escape(nxt["title"])}</a>'
        pager += "</nav>"
        src = a["path"].as_posix()
        edit = (f'<p class="edit"><a href="{REPO}/edit/main/{src}">Edit this page on GitHub</a> · '
                f'<a href="{REPO}/issues/new?title={html.escape(a["slug"])}%3A%20">Report a problem</a></p>')
        body = f"""<div class="layout"><aside class="side"><p class="sec-title"><span>{s['num']}</span>{html.escape(s['title'])}</p>
<ol>{side}</ol></aside>
<main class="article"><div class="crumbs"><a href="index.html">Contents</a> › <a href="index.html#part-{p['num']}">{html.escape(p['title'])}</a> › {html.escape(s['title'])}</div>
<h1>{html.escape(a['title'])}{DEEP_BADGE if a['deep'] else ''}</h1>{content}{pager}{edit}</main></div>"""
        (OUT / f"{a['slug']}.html").write_text(page(f"{a['title']} · {SITE}", body), encoding="utf-8")

    idx = f'<section class="intro"><h1>systemsengineering<b>.info</b></h1><p>{TAGLINE} Written for developers who know Java (see java.info): start at the top and keep going.</p></section>'
    for p in parts:
        idx += f'<section class="part" id="part-{p["num"]}"><div class="part-head"><div class="num">{p["num"]}</div><div><h2>{html.escape(p["title"])}</h2><p>{html.escape(p["intro"])}</p></div></div><div class="sections">'
        for s in p["sections"]:
            lis = "".join(f'<li><a href="{a["slug"]}.html">{html.escape(a["title"])}</a>{DEEP_BADGE if a["deep"] else ""}</li>' for a in s["articles"])
            idx += f'<div class="section-card"><h3><em>{s["num"]}</em>{html.escape(s["title"])}</h3><ol>{lis}</ol></div>'
        idx += "</div></section>"
    idx += f'<footer>{SITE} is an <a href="{REPO}">open-source tutorial</a>: fixes and new articles are welcome. Examples in Java.</footer>'
    (OUT / "index.html").write_text(page(f"{SITE}: learn backend and systems engineering step by step", idx), encoding="utf-8")
    words = sum(len(a["body"].split()) for _, _, a in flat)
    if BROKEN:
        print("Broken info: links:\n  " + "\n  ".join(sorted(set(BROKEN))))
        if "--allow-broken" not in sys.argv:
            sys.exit(1)
    print(f"{len(flat)} articles, {sum(len(a['tasks']) for _, _, a in flat)} tasks, {words} words -> {OUT}")


if __name__ == "__main__":
    build()

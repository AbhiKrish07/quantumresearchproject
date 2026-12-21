"""Export a finished research run as linked Markdown notes (Obsidian, Heptabase import, Logseq, Foam) or push it to Notion.
The bundle is one note for the question and answer, one note per source, and an index; [n] citations become [[wikilinks]] to the source notes."""
from __future__ import annotations
import re, io, zipfile, os, json, datetime
import httpx

def slug(s: str, n: int = 60) -> str:
    t = re.sub(r"[\\/:*?\"<>|#^\[\]]+", " ", s or "").strip(); t = re.sub(r"\s+", " ", t)[:n].strip(" .")
    return t or "untitled"

def _yaml(v) -> str:
    return json.dumps(str(v), ensure_ascii=False)

def build_notes(question: str, answer: str, sources: list, takeaway: str = "", experiments: list | None = None, created: str | None = None) -> dict:
    """-> {filename: markdown}. Pure function, deterministic given the inputs."""
    created = created or datetime.date.today().isoformat(); names = {}
    for s in sources:
        n = s.get("n") or (len(names) + 1); names[n] = f"Source {n} - {slug(s.get('title', ''), 70)}"
    def link(m):
        n = int(m.group(1)); return f"[[{names[n]}]]" if n in names else m.group(0)
    body = re.sub(r"\[(\d+)\]", link, answer or "")
    qname = f"Question - {slug(question)}"; files = {}
    ex = "\n".join(f"- `{e.get('kind', '')}`: {json.dumps(e.get('summary', ''), default=str)[:300]}" for e in (experiments or []))
    files[qname + ".md"] = (f"---\ntype: research-question\ncreated: {created}\ntags: [qubit-research, question]\nsources: {len(names)}\n---\n# {question}\n\n"
                            + (f"> {takeaway}\n\n" if takeaway else "") + body + ("\n\n## Experiments run\n" + ex if ex else "") + "\n")
    for s in sources:
        n = s.get("n") or 0; au = ", ".join(s.get("authors") or [])
        files[names.get(n, f"Source {n}") + ".md"] = (f"---\ntype: source\ntitle: {_yaml(s.get('title', ''))}\nauthors: {_yaml(au)}\nyear: {s.get('year') or ''}\nurl: {_yaml(s.get('url', ''))}\n"
                                                      f"tags: [qubit-research, source]\n---\n# {s.get('title', '')}\n\n{au} ({s.get('year') or 'n.d.'})\n\n{s.get('url', '')}\n\nCited from [[{qname}]].\n")
    files["Index.md"] = f"# Qubit Research export\n\n- [[{qname}]]\n" + "".join(f"- [[{v}]]\n" for v in names.values())
    return files

def zip_notes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            if "/" in name or "\\" in name or name.startswith("."): raise ValueError("unsafe file name")
            z.writestr(name, text)
    return buf.getvalue()

# ------------------------------------------------------------------ Notion
def _blocks(markdown: str) -> list:
    out = []
    for para in re.split(r"\n{2,}", markdown):
        p = para.strip()
        if not p: continue
        m = re.match(r"(#{1,3})\s+(.*)", p)
        kind, text = (f"heading_{len(m.group(1))}", m.group(2)) if m else ("paragraph", p)
        for i in range(0, len(text), 1900): out.append({"object": "block", "type": kind, kind: {"rich_text": [{"type": "text", "text": {"content": text[i:i + 1900]}}]}})
    return out[:95]       # Notion accepts at most 100 children per request

def notion_push(title: str, markdown: str, token: str | None = None, parent: str | None = None) -> dict:
    token = token or os.getenv("NOTION_TOKEN", "").strip(); parent = parent or os.getenv("NOTION_PARENT_PAGE_ID", "").strip()
    if not token or not parent: raise PermissionError("NOTION_TOKEN and NOTION_PARENT_PAGE_ID must be set")
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", parent): raise ValueError("NOTION_PARENT_PAGE_ID is not a valid page id")
    r = httpx.post("https://api.notion.com/v1/pages", headers={"Authorization": "Bearer " + token, "Notion-Version": "2022-06-28"}, timeout=20,
                   json={"parent": {"page_id": parent}, "properties": {"title": {"title": [{"text": {"content": title[:200]}}]}}, "children": _blocks(markdown)})
    if r.status_code >= 400: raise RuntimeError(f"Notion rejected the page ({r.status_code})")
    j = r.json(); return dict(id=j.get("id"), url=j.get("url"))

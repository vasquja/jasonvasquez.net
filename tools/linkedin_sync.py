#!/usr/bin/env python3
"""Update index.html from a LinkedIn data export.

LinkedIn has no API that lets a member outside the EU/EEA and Switzerland read
their own profile, so the export (Settings > Data privacy > Get a copy of your
data) is the only sanctioned source. This script reads that zip, or a folder it
was unpacked into, and rewrites the regions of index.html that sit between
`<!-- linkedin:NAME -->` and `<!-- /linkedin:NAME -->` markers. Everything
outside the markers stays hand-written.

    python3 tools/linkedin_sync.py ~/Downloads/Basic_LinkedInDataExport_*.zip
    python3 tools/linkedin_sync.py --dry-run     # newest export in ~/Downloads

The export also holds private data (birth date, address, contacts, messages).
The script reads only the columns named in TABLES and never copies the export,
so keep the zip itself out of this public repository.

Standard library only. Presentation details LinkedIn cannot hold (skill groups,
bold phrases, certification abbreviations) live in tools/linkedin_sync.json.
"""

import argparse
import csv
import datetime as dt
import difflib
import html
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# File in the export -> the columns used, each with the header names accepted
# for it. The first column listed identifies the header row.
TABLES = {
    "Profile.csv": {
        "headline": ("headline",),
        "summary": ("summary",),
    },
    "Positions.csv": {
        "title": ("title",),
        "company": ("company name", "company"),
        "description": ("description",),
        "location": ("location",),
        "start": ("started on", "start date"),
        "end": ("finished on", "end date"),
    },
    "Projects.csv": {
        "title": ("title", "name"),
        "description": ("description",),
        "url": ("url",),
    },
    "Certifications.csv": {
        "name": ("name",),
        "authority": ("authority", "issuer"),
        "start": ("started on", "start date"),
        "end": ("finished on", "end date"),
    },
    "Courses.csv": {
        "name": ("name",),
        "number": ("number",),
    },
    "Skills.csv": {
        "name": ("name", "skill"),
    },
}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DATE_FORMATS = ("%b %Y", "%B %Y", "%Y-%m", "%m/%Y", "%Y-%m-%d", "%d %b %Y", "%b %d, %Y")
BULLET = r"[•·▪◦●*\-–—]"
ARROW = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 17 17 7M8 7h9v9"/></svg>'


class SyncError(Exception):
    pass


# ---------------------------------------------------------------- the export

class Export:
    """A LinkedIn data export: the zip as downloaded, or a folder of its CSVs."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.is_dir():
            self._zip = None
            self._names = {p.name.lower(): p for p in self.path.rglob("*.csv")}
        elif zipfile.is_zipfile(self.path):
            self._zip = zipfile.ZipFile(self.path)
            self._names = {Path(n).name.lower(): n for n in self._zip.namelist() if n.lower().endswith(".csv")}
        else:
            raise SyncError(f"{self.path} is neither a zip file nor a folder")
        if not self._names:
            raise SyncError(f"{self.path} contains no CSV files, so it does not look like a LinkedIn export")

    def table(self, filename):
        """Rows of one export file as dicts, or None when the file is absent."""
        member = self._names.get(filename.lower())
        if member is None:
            return None
        raw = self._zip.read(member) if self._zip else member.read_bytes()
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"), newline="")))
        columns = TABLES[filename]
        key_aliases = next(iter(columns.values()))

        # Some export files open with a "Notes:" preamble, so look for the header.
        for at, row in enumerate(rows[:15]):
            header = [" ".join(cell.lower().split()) for cell in row]
            if any(alias in header for alias in key_aliases):
                break
        else:
            first = rows[0] if rows else []
            raise SyncError(
                f"{filename}: no header row with a {key_aliases[0]!r} column. First row was {first}. "
                "LinkedIn may have changed the export format; add the new header name to TABLES."
            )

        index = {}
        for field, aliases in columns.items():
            index[field] = next((header.index(a) for a in aliases if a in header), None)
        out = []
        for row in rows[at + 1:]:
            record = {f: (row[i].strip() if i is not None and i < len(row) else "") for f, i in index.items()}
            if any(record.values()):
                out.append(record)
        return out


def newest_download():
    downloads = Path.home() / "Downloads"
    found = [p for p in downloads.glob("*.zip") if re.search(r"linkedin.*export", p.name, re.I)]
    if not found:
        raise SyncError(f"No LinkedIn export zip found in {downloads}. Pass the path to the export.")
    return max(found, key=lambda p: p.stat().st_mtime)


# -------------------------------------------------------------------- helpers

def parse_date(text):
    """'Aug 2025', '2025-08' or '2025' -> (year, month or 0). None when empty."""
    text = " ".join(text.split())
    if not text:
        return None
    if re.fullmatch(r"\d{4}", text):
        return (int(text), 0)
    for fmt in DATE_FORMATS:
        try:
            d = dt.datetime.strptime(text, fmt)
            return (d.year, d.month)
        except ValueError:
            pass
    raise SyncError(f"Unrecognised date {text!r} in the export; add its format to DATE_FORMATS.")


def month_year(date):
    year, month = date
    return f"{MONTHS[month - 1]} {year}" if month else str(year)


def esc(text):
    return html.escape(text, quote=False).replace("\u00a0", "&nbsp;")


def lookup(mapping, key):
    """Case-insensitive lookup in a config mapping."""
    wanted = key.casefold()
    return next((v for k, v in mapping.items() if k.casefold() == wanted), None)


def paragraphs(text):
    return [line.strip() for line in re.split(r"\r?\n", text) if line.strip()]


def bullets(description):
    """Split a position description into bullet points."""
    lines = paragraphs(description)
    if len(lines) == 1 and re.match(rf"{BULLET}\s", lines[0]):
        # Line breaks lost in the export: split where the next bullet mark starts.
        lines = re.split(rf"\s+(?=•\s)|\s{{2,}}(?={BULLET}\s)", lines[0])
    return [text for text in (re.sub(rf"^{BULLET}\s+", "", line).strip() for line in lines) if text]


def short_company(name):
    return re.sub(r",?\s+(L\.?P\.?|LLC|Inc\.?|Ltd\.?|Corp\.?|Co\.?|PLC|GmbH)$", "", name, flags=re.I)


# ------------------------------------------------------------------ rendering
# Each renderer returns the lines that go between a pair of markers, indented
# relative to the marker.

class Renderer:
    def __init__(self, config, today, warn):
        self.config = config
        self.today = today
        self.warn = warn
        self._unused_emphasis = set(config.get("emphasis", []))

    def emphasise(self, text):
        out = esc(text)
        for phrase in self.config.get("emphasis", []):
            if esc(phrase) in out:
                out = out.replace(esc(phrase), f"<strong>{esc(phrase)}</strong>", 1)
                self._unused_emphasis.discard(phrase)
        return out

    def finish(self):
        for phrase in sorted(self._unused_emphasis):
            self.warn(f"emphasis phrase not found in any position, so nothing is bold for it: {phrase!r}")

    def sorted_positions(self, rows):
        for row in rows:
            row["_start"] = parse_date(row["start"]) or (0, 0)
            row["_end"] = parse_date(row["end"])
        return sorted(rows, key=lambda r: (r["_end"] is None, r["_end"] or (0, 0), r["_start"]), reverse=True)

    def role(self, positions):
        current = positions[0]
        return f"{esc(current['title'])} · {esc(short_company(current['company']))}"

    def about(self, summary):
        return [f"<p>{esc(p)}</p>" for p in paragraphs(summary)]

    def experience(self, positions):
        groups = []
        for job in positions:
            if groups and groups[-1][0]["company"].casefold() == job["company"].casefold():
                groups[-1].append(job)
            else:
                groups.append([job])

        lines = []
        for jobs in groups:
            first = min(j["_start"] for j in jobs)[0]
            last = "present" if any(j["_end"] is None for j in jobs) else str(max(j["_end"] for j in jobs)[0])
            span = f"{first} to {last}" if str(first) != last else last
            lines.append(f'<p class="org"><strong>{esc(jobs[0]["company"])}</strong><span>{span}</span></p>')
            lines.append('<ol class="timeline">')
            for job in jobs:
                end = month_year(job["_end"]) if job["_end"] else "present"
                team = lookup(self.config.get("teams", {}), job["title"])
                sub = ", ".join(part for part in (team, job["location"]) if part)
                lines.append(f'  <li class="job{"" if job["_end"] else " current"}">')
                lines.append('    <div class="job-head">')
                lines.append(f"      <h3>{esc(job['title'])}</h3>")
                lines.append(f"      <time>{month_year(job['_start'])} to {end}</time>")
                lines.append("    </div>")
                if sub:
                    lines.append(f'    <p class="job-sub">{esc(sub)}</p>')
                points = bullets(job["description"])
                if points:
                    lines.append("    <ul>")
                    lines.extend(f"      <li>{self.emphasise(point)}</li>" for point in points)
                    lines.append("    </ul>")
                lines.append("  </li>")
            lines.append("</ol>")
        return lines

    def projects(self, rows):
        lines = []
        for row in rows:
            url = row["url"]
            kicker = lookup(self.config.get("project_kickers", {}), url or row["title"])
            lines.append('<article class="card">')
            if kicker:
                lines.append(f'  <p class="kicker">{esc(kicker)}</p>')
            if url:
                shown = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
                lines.append(
                    f'  <h3><a href="{html.escape(url)}" data-print="{html.escape(shown)}">'
                    f"{esc(row['title'])}{ARROW}</a></h3>"
                )
            else:
                lines.append(f"  <h3>{esc(row['title'])}</h3>")
            if row["description"]:
                lines.append(f"  <p>{esc(' '.join(paragraphs(row['description'])))}</p>")
            lines.append("</article>")
        return lines

    def certifications(self, rows):
        lines = []
        for row in rows:
            name, abbr = row["name"], None
            trailing = re.fullmatch(r"(.+?)\s*\(([A-Za-z0-9+.\- ]{2,12})\)", name)
            if trailing:
                name, abbr = trailing.groups()
            extra = lookup(self.config.get("certifications", {}), name) or {}
            abbr = extra.get("abbr") or abbr or row["authority"] or name
            start, end = parse_date(row["start"]), parse_date(row["end"])
            if start and end:
                lapsed = end < (self.today.year, self.today.month)
                when = f"{'held' if lapsed else 'valid'} {start[0]} to {end[0]}"
            elif start:
                when = f"issued {start[0]}"
            else:
                when = ""
            small = " · ".join(part for part in (extra.get("note"), when) if part)
            lines.append(
                f"<li><b>{esc(abbr)}</b><span>{esc(name)}</span>"
                + (f"<small>{esc(small)}</small>" if small else "")
                + "</li>"
            )
        return lines

    def courses(self, rows):
        found = []
        for row in rows:
            number, name = row["number"], row["name"]
            if not number:
                # "SEC401: Security Essentials" entered as the course name alone.
                prefixed = re.fullmatch(r"([A-Z]{2,5}[- ]?\d{2,4}[A-Z]?)\s*[:\-–—]\s*(.+)", name)
                if prefixed:
                    number, name = prefixed.groups()
            found.append((number, name))
        found.sort(key=lambda course: (not course[0], course[0], course[1]))
        return [
            "<li>" + (f"<code>{esc(number)}</code>" if number else "") + f"<span>{esc(name)}</span></li>"
            for number, name in found
        ]

    def skills(self, rows):
        have = {row["name"].casefold(): row["name"] for row in rows}
        groups, placed = [], set()
        for heading, wanted in self.config.get("skill_groups", {}).items():
            members = [have[w.casefold()] for w in wanted if w.casefold() in have]
            placed.update(m.casefold() for m in members)
            if members:
                groups.append((heading, members))
        rest = [name for key, name in have.items() if key not in placed]
        if rest:
            groups.append(("Other", rest))
            self.warn(
                "skills with no group in tools/linkedin_sync.json, listed under 'Other': " + ", ".join(rest)
            )
        lines = []
        for heading, members in groups:
            lines.append("<div>")
            lines.append(f"  <h3>{esc(heading)}</h3>")
            lines.append('  <ul class="tags">')
            lines.extend(f"    <li>{esc(member)}</li>" for member in members)
            lines.append("  </ul>")
            lines.append("</div>")
        return lines


# ------------------------------------------------------------------- splicing

def splice(doc, name, content):
    """Replace what sits between the markers for `name`.

    A list of lines fills a block region (markers on their own lines); a string
    fills an inline region. Returns the document unchanged if it has no such
    marker, so a section can be taken back under hand editing by deleting its
    markers.
    """
    open_, close = f"<!-- linkedin:{name} -->", f"<!-- /linkedin:{name} -->"
    if isinstance(content, str):
        pattern = re.compile(re.escape(open_) + r"[^\n]*?" + re.escape(close))
        replacement = open_ + content + close
    else:
        pattern = re.compile(
            r"^(?P<indent>[ \t]*)" + re.escape(open_) + r"\n.*?^[ \t]*" + re.escape(close),
            re.M | re.S,
        )
        replacement = None
    match = pattern.search(doc)
    if not match:
        return doc, False
    if replacement is None:
        indent = match.group("indent")
        body = "".join(f"{indent}{line}\n" for line in content)
        replacement = f"{indent}{open_}\n{body}{indent}{close}"
    return doc[: match.start()] + replacement + doc[match.end():], True


def sync(doc, export, config, today):
    """Return (new document, names of regions that changed, warnings)."""
    warnings = []
    render = Renderer(config, today, warnings.append)
    regions = {}

    def source(filename, needs):
        rows = export.table(filename)
        if not rows:
            warnings.append(f"{filename} is missing or empty in the export; left {needs} as it was")
        return rows

    profile = source("Profile.csv", "the About text")
    if profile and profile[0]["summary"]:
        regions["about"] = render.about(profile[0]["summary"])

    positions = source("Positions.csv", "Experience and the role line")
    if positions:
        positions = render.sorted_positions(positions)
        regions["role"] = render.role(positions)
        regions["experience"] = render.experience(positions)
        render.finish()

    for name, filename, label in (
        ("projects", "Projects.csv", "Projects"),
        ("certifications", "Certifications.csv", "the certifications"),
        ("courses", "Courses.csv", "the course list"),
        ("skills", "Skills.csv", "Skills"),
    ):
        rows = source(filename, label)
        if rows:
            regions[name] = getattr(render, name)(rows)

    new, changed = doc, []
    for name, content in regions.items():
        before = new
        new, found = splice(new, name, content)
        if not found:
            warnings.append(f"index.html has no linkedin:{name} markers; that part was not updated")
        elif new != before:
            changed.append(name)

    if changed:
        # The footer date. No markers here: a comment inside the line would split
        # the text and change how the font shapes the neighbouring glyphs.
        new = re.sub(r"(©\s*)\d{4}", rf"\g<1>{today.year}", new, count=1)
        new = re.sub(r"(Last updated )[A-Z][a-z]+ \d{4}", rf"\g<1>{today:%B %Y}", new, count=1)

    if positions:
        title = positions[0]["title"]
        described = re.search(r'<meta name="description" content="([^"]*)"', new)
        if described and title.casefold() not in html.unescape(described.group(1)).casefold():
            warnings.append(
                f"current title is {title!r}, but the hand-written meta description, og:description "
                "and lead do not mention it; check them"
            )
    return new, changed, warnings


# ------------------------------------------------------------------------ CLI

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("export", nargs="?", help="export zip or unpacked folder (default: newest in ~/Downloads)")
    parser.add_argument("--html", type=Path, default=ROOT / "index.html", help="page to update")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_suffix(".json"))
    parser.add_argument("--dry-run", action="store_true", help="print the diff and leave the page alone")
    args = parser.parse_args(argv)

    try:
        export = Export(args.export or newest_download())
        config = json.loads(args.config.read_text(encoding="utf-8")) if args.config.exists() else {}
        doc = args.html.read_text(encoding="utf-8")
        new, changed, warnings = sync(doc, export, config, dt.date.today())
    except SyncError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"Read {export.path}")
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if not changed:
        print("index.html already matches the export.")
        return 0
    print("Changed: " + ", ".join(changed))
    if args.dry_run:
        sys.stdout.writelines(
            difflib.unified_diff(doc.splitlines(True), new.splitlines(True), "index.html", "index.html (synced)")
        )
    else:
        args.html.write_text(new, encoding="utf-8")
        print(f"Wrote {args.html}. Review with `git diff`, then commit and push.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

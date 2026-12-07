"""Tests for linkedin_sync.py. Run with: python3 -m unittest discover tools"""

import csv
import datetime as dt
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import linkedin_sync as ls

TODAY = dt.date(2026, 12, 7)

PAGE = """\
<p class="eyebrow"><!-- linkedin:role -->Old role<!-- /linkedin:role --></p>
<meta name="description" content="Ada is a Staff Engineer at Example.">
<section>
  <!-- linkedin:about -->
  <p>Old about.</p>
  <!-- /linkedin:about -->
  <!-- linkedin:experience -->
  <p>Old experience.</p>
  <!-- /linkedin:experience -->
  <ul>
    <!-- linkedin:courses -->
    <li>Old course</li>
    <!-- /linkedin:courses -->
  </ul>
  <!-- linkedin:skills -->
  <!-- /linkedin:skills -->
</section>
<footer>© 2020 Ada · Last updated May 2020</footer>
"""

POSITIONS = [
    ["Company Name", "Title", "Description", "Location", "Started On", "Finished On"],
    ["Earlier Co", "Engineer", "", "Remote", "Jan 2015", "Mar 2019"],
    ["Example Inc.", "Staff Engineer", "• Built <things> & shipped\n• Cut cost by half", "Leeds, UK", "Jun 2022", ""],
    ["Example Inc.", "Engineer", "One paragraph.", "", "2019-04", "2022-06"],
]


def make_export(folder, files, preamble=""):
    path = Path(folder) / "Basic_LinkedInDataExport_12-07-2026.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, rows in files.items():
            buffer = io.StringIO()
            csv.writer(buffer).writerows(rows)
            archive.writestr(name, "﻿" + preamble + buffer.getvalue())
    return ls.Export(path)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_sync(self, files, config=None, page=PAGE, **kwargs):
        return ls.sync(page, make_export(self.tmp.name, files, **kwargs), config or {}, TODAY)

    def test_positions_are_ordered_grouped_and_escaped(self):
        new, changed, _ = self.run_sync({"Positions.csv": POSITIONS}, {"emphasis": ["Cut cost by half"]})
        self.assertEqual(changed, ["role", "experience"])
        self.assertIn("<!-- linkedin:role -->Staff Engineer · Example<!-- /linkedin:role -->", new)
        self.assertIn('<p class="org"><strong>Example Inc.</strong><span>2019 to present</span></p>', new)
        self.assertIn('<p class="org"><strong>Earlier Co</strong><span>2015 to 2019</span></p>', new)
        self.assertLess(new.index("Example Inc."), new.index("Earlier Co"))
        self.assertIn('    <li class="job current">', new)
        self.assertIn("<time>Jun 2022 to present</time>", new)
        self.assertIn("<time>Apr 2019 to Jun 2022</time>", new)
        self.assertIn("<li>Built &lt;things&gt; &amp; shipped</li>", new)
        self.assertIn("<li><strong>Cut cost by half</strong></li>", new)
        self.assertNotIn("Old experience", new)

    def test_only_regions_with_data_change(self):
        new, changed, warnings = self.run_sync({"Positions.csv": POSITIONS})
        self.assertIn("<p>Old about.</p>", new)
        self.assertIn("<li>Old course</li>", new)
        self.assertTrue(any("Courses.csv is missing" in w for w in warnings))
        self.assertIn("<footer>© 2026 Ada · Last updated December 2026</footer>", new)

    def test_second_run_changes_nothing(self):
        files = {"Positions.csv": POSITIONS, "Skills.csv": [["Name"], ["Python"]]}
        once, _, _ = self.run_sync(files)
        twice, changed, _ = self.run_sync(files, page=once)
        self.assertEqual(changed, [])
        self.assertEqual(once, twice)

    def test_header_is_found_after_a_notes_preamble(self):
        new, _, _ = self.run_sync({"Skills.csv": [["Name"], ["Python"]]}, preamble="Notes:\n\"Some explanation\"\n\n")
        self.assertIn("<li>Python</li>", new)
        self.assertNotIn("Some explanation", new)

    def test_unknown_layout_is_an_error_not_a_guess(self):
        with self.assertRaisesRegex(ls.SyncError, "Positions.csv: no header row"):
            self.run_sync({"Positions.csv": [["Employer", "Role"], ["Example", "Engineer"]]})

    def test_private_profile_columns_never_reach_the_page(self):
        profile = [
            ["First Name", "Address", "Birth Date", "Headline", "Summary", "Zip Code"],
            ["Ada", "1 Private Street", "Jan 1", "Engineer", "First paragraph.\n\nSecond paragraph.", "00000"],
        ]
        new, changed, _ = self.run_sync({"Profile.csv": profile})
        self.assertEqual(changed, ["about"])
        self.assertIn("  <p>First paragraph.</p>\n  <p>Second paragraph.</p>\n", new)
        for private in ("1 Private Street", "Jan 1", "00000"):
            self.assertNotIn(private, new)

    def test_skills_follow_config_groups_and_flag_the_rest(self):
        skills = [["Name"], ["Go"], ["python"], ["Sigma"]]
        config = {"skill_groups": {"Detection": ["Sigma", "YARA"], "Code": ["Python"]}}
        new, _, warnings = self.run_sync({"Skills.csv": skills}, config)
        self.assertLess(new.index("<h3>Detection</h3>"), new.index("<h3>Code</h3>"))
        self.assertLess(new.index("<h3>Code</h3>"), new.index("<h3>Other</h3>"))
        self.assertNotIn("YARA", new)
        self.assertTrue(any("Other" in w and "Go" in w for w in warnings))

    def test_courses_sort_by_number_and_split_a_prefixed_name(self):
        courses = [["Name", "Number"], ["Security Essentials", "SEC401"], ["FOR608: Enterprise IR", ""], ["Rhetoric", ""]]
        new, _, _ = self.run_sync({"Courses.csv": courses})
        expected = (
            "    <li><code>FOR608</code><span>Enterprise IR</span></li>\n"
            "    <li><code>SEC401</code><span>Security Essentials</span></li>\n"
            "    <li><span>Rhetoric</span></li>\n"
        )
        self.assertIn(expected, new)

    def test_title_missing_from_meta_description_is_flagged(self):
        rows = [POSITIONS[0], ["Example Inc.", "Principal Engineer", "", "", "Jan 2026", ""]]
        _, _, warnings = self.run_sync({"Positions.csv": rows})
        self.assertTrue(any("meta description" in w for w in warnings))


class HelperTest(unittest.TestCase):
    def test_dates(self):
        for text, want in {"Aug 2025": (2025, 8), "August 2025": (2025, 8), "2025-08": (2025, 8), "2025": (2025, 0), "": None}.items():
            self.assertEqual(ls.parse_date(text), want)
        with self.assertRaises(ls.SyncError):
            ls.parse_date("sometime")

    def test_bullets_survive_flattened_line_breaks(self):
        self.assertEqual(ls.bullets("• One  • Two • Three"), ["One", "Two", "Three"])
        self.assertEqual(ls.bullets("- One, well-made  - Two"), ["One, well-made", "Two"])
        self.assertEqual(ls.bullets("Plain sentence - with a dash."), ["Plain sentence - with a dash."])

    def test_certifications(self):
        render = ls.Renderer({"certifications": {"Widget Pro": {"abbr": "WP", "note": "W101"}}}, TODAY, lambda w: None)
        rows = [
            {"name": "GIAC Penetration Tester (GPEN)", "authority": "GIAC", "start": "Mar 2018", "end": "Mar 2022"},
            {"name": "Widget Pro", "authority": "Widgets", "start": "2025", "end": ""},
        ]
        self.assertEqual(render.certifications(rows), [
            "<li><b>GPEN</b><span>GIAC Penetration Tester</span><small>held 2018 to 2022</small></li>",
            "<li><b>WP</b><span>Widget Pro</span><small>W101 · issued 2025</small></li>",
        ])

    def test_splice_leaves_a_page_without_markers_alone(self):
        self.assertEqual(ls.splice("<p>hand-written</p>", "about", ["<p>x</p>"]), ("<p>hand-written</p>", False))


if __name__ == "__main__":
    unittest.main()

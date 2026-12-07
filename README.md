# jasonvasquez.net

Personal site and CV. Single static page, no build step.

- `index.html` is the whole site.
- `fonts/` holds Geist and Geist Mono (SIL OFL), self-hosted and subset to Latin so the page makes no third-party requests.
- `CNAME` tells GitHub Pages to serve at `jasonvasquez.net`. Do not delete it.
- `.nojekyll` skips Jekyll processing.
- `tools/` holds the LinkedIn sync script, its settings, and its tests.

Deploys automatically from `main` via GitHub Pages.

## Updating the CV from LinkedIn

LinkedIn is the source for the role line, About text, Experience, Projects, certifications, courses, and Skills. In `index.html` each of those sits between `<!-- linkedin:NAME -->` and `<!-- /linkedin:NAME -->` markers, and `tools/linkedin_sync.py` rewrites what is between them from a LinkedIn data export. Edit those parts on LinkedIn, not here: the next sync overwrites hand edits inside the markers.

LinkedIn offers no API for reading your own profile outside the EU/EEA and Switzerland, so the export is the trigger and one step stays manual:

1. Edit the profile on LinkedIn.
2. On LinkedIn, open Settings, then Data privacy, then Get a copy of your data. Request the export and download the zip when LinkedIn emails that it is ready.
3. Run the sync, review, and publish:

   ```sh
   python3 tools/linkedin_sync.py            # newest export zip in ~/Downloads
   git diff                                  # check what changed
   git commit -am "Sync CV from LinkedIn" && git push
   ```

   Pass a path to use a specific zip or unpacked folder, and `--dry-run` to see the diff without writing.

The export also contains private data such as birth date, address, contacts, and messages. The script reads only the profile columns it needs and never copies the export. This repository is public, so keep the zip out of it; `.gitignore` blocks `*.zip` as a backstop.

### What the sync does not own

- The lead sentence, the four numbers under About, the page description tags, and the contact links are hand-written. The script warns when the current job title no longer appears in the description.
- A section whose file is missing from the export is left as it was, with a warning, so an incomplete export cannot empty the page.
- Deleting a pair of markers returns that section to hand editing.

### Presentation settings

`tools/linkedin_sync.json` holds what LinkedIn has no field for:

- `skill_groups`: the heading each skill appears under, and the order. LinkedIn decides which skills appear; a skill with no group is listed under "Other" and reported.
- `emphasis`: phrases to set in bold wherever they appear in a position description.
- `teams`: a team name to show before the location, by job title.
- `project_kickers`: the small label above a project card, by project URL.
- `certifications`: an abbreviation and a note for each certification, by name.

### Tests

```sh
python3 -m unittest discover tools
```

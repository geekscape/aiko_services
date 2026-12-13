---
title: "Aiko Services: Release Process Guide"
description: How to release Aiko Services end-to-end — test, update the
  documentation and constitution, write the release notes, set the release
  date, tag, clean-clone build, token-based publish to PyPI, GitHub release
  page, release announcements and post-release fixes
type: guide
audience: [project-lead, ai-coding-agents]
status: operational
ste: adapted
related: [g_03_AgentContext, e_06_TestingStrategy]
last_updated: 2026-12-13
---

# Aiko Services: Release Process Guide

**Goal:**

Release a new version of Aiko Services to
[PyPI](https://pypi.org/project/aiko_services) reliably and repeatably.
This guide records the process as it was done for the v0.7 release
(2026-07-06), including the sharp edges discovered along the way.

**Status:**
Document g_01_ReleaseProcessGuide. Operational. Revise it as each release teaches.

---

## 1. The release process in one paragraph

A release is eight steps, in this order:

1. **Test** the release.
2. **Update the documentation and constitution.**
3. **Write the release notes.**
4. **Update the version identifier and date** (in *two* files).
5. **Tag** the local and the remote repository.
6. **Build and publish** to PyPI. Build from a *fresh git clone*, never
   from a development working tree. Use Hatch and an API token.
7. **Update the GitHub release web-page.**
8. **Announce** the release to the downstream users of Aiko Services and
   to the AI + ML + Robotics community.

PyPI releases are immutable. You can never overwrite or upload a
published file again. Thus you correct a mistake with a `X.Y.postN`
post-release. Never "fix" the original.

---

## 2. Step 1: Test the release

Test *before* touching versions, tags or packages — everything after this
step assumes the code being released works.

- Run the unit test suite: `hatch run test`, or a bare `pytest`. Both
  are pinned to `src/aiko_services/tests/unit` by the
  `[tool.pytest.ini_options] testpaths` setting in `pyproject.toml`
  (hardened in the v0.8 cycle). The 25 tests need no MQTT broker
- Confirm GitHub Actions Continuous Integration is green on `master`.
  CI runs the *flake8* critical checks and the unit tests on Python 3.9
  through 3.14. CI runs on each push, each pull request and each `v*`
  tag push
- Aiko Services supports Python 3.9 through 3.14 (see `requires-python`
  in `pyproject.toml`). Spot-check the oldest and the newest supported
  versions locally when the release touches the runtime core — the CI
  matrix then repeats that check permanently
- Manually exercise the core distributed system: `mosquitto`,
  `aiko_registrar`, `aiko_dashboard` (`scripts/system_start.sh`), the
  `examples/aloha_honua/` Actors and a representative Pipeline
- Formal release test gates (conformance traces, golden traces) are being
  defined in [Testing Strategy](e_06_TestingStrategy.md). As those land,
  they become mandatory here

**Sharp edges** (v0.8 cycle) ...

- Do not pin `requires-python` to an exact patch version. The bound
  `<=3.14.6` made `pip install` refuse Python 3.14.7. Use an open bound,
  for example `>=3.9.0,<3.15`
- The pinned binary dependencies (Pillow 10.4, pyzmq 26.2, psutil 6.0,
  wrapt 1.16) publish no Python 3.14 wheels. A source build of pyzmq
  fails on 3.14. The pins therefore split on environment markers in
  `pyproject.toml`: Python 3.9–3.13 keep the tested pins, and Python
  3.14 installs the first wheel-bearing releases

---

## 3. Step 2: Update the documentation and constitution

Bring the documentation up to date with what actually ships, *before*
writing the release notes (the notes then describe a finished release).

- Update the tracked `documentation/` tree for features shipping in the
  release: [concepts guide](../concepts/ReadMe.md),
  [PipelineElements guide](../elements/ReadMe.md),
  [examples guide](../examples/ReadMe.md) and the top-level `ReadMe.md`
  (Features, Documentation, Examples sections)
- Standing artifacts from the v0.8 cycle onward, updated each release:
  the `documentation/ReadMe.md` "how to read this documentation" index,
  `documentation/whats_new.md` (short, announcement-friendly — the
  canonical source for step 8), `documentation/getting_started.md` and
  the exported diagrams under `documentation/diagrams/`
- Links in the top-level `ReadMe.md` that must render on the PyPI
  project page must be absolute GitHub URLs. PyPI renders the ReadMe
  from the uploaded package metadata, so relative links break there
- Append each constitution-tree change to the
  [constitution journal](log.md) in the same change, per the standing
  rule
- Fold release-process lessons into *this* guide and the top-level
  `ReadMe.md` "Installing for package maintainers" section
- Note: the constitution is the tracked, public, top-level
  `constitution/` tree (public since 2026-08-27). A constitution change
  is a move through the governance ceremony
  ([tutorial](../documentation/tutorials/using_the_public_constitution.md)),
  never a routine release edit

---

## 4. Step 3: Write the release notes

`documentation/release_notes.md` is a single Open Knowledge Format (OKF)
document holding the notes for *all* releases, most recent first.  Its
structure is ...

```markdown
---
title: Aiko Services release notes
description: Release notes for each Aiko Services version — GitHub full
  changelog link, features, testing and bug fixes — most recent release
  first
type: release-notes
audience: [developers, end-users]
status: operational
version: "<latest release, e.g 0.7>"
last_updated: <YYYY-MM-DD of latest release>
---

# Aiko Services release notes

<one-sentence intro>

---

## Release Notes vX.Y      <-- new release: insert here, above previous

### Features

### Testing

### Bug Fixes

---

## Release Notes vX.Y-1
...
```

For each release, in the same edit ...

1. Insert a new `## Release Notes vX.Y` section (with a `---` horizontal
   rule separator) *above* the previous release's section
2. Bump the front-matter `version` and `last_updated` fields to match

Content of the new section, in the established style ...

- **Full Changelog** link, for example
  `https://github.com/geekscape/aiko_services/compare/v0.6...v0.7`
- **`### Features`** — review the complete `git log vPREV..HEAD`, then
  select, group and summarize by theme.  A large theme (for example Pipeline
  improvements) becomes one bullet with a nested sub-list.  Flag API /
  import breaks in **bold**.  Omit WIP iterations, version-bump commits
  and typo fixes — the Full Changelog link covers those
- **`### Testing`** — supported Python version range, CI, new test
  capabilities
- **`### Bug Fixes`** — including community PR numbers, for example
  (PR#42, PR#45)

Note: the heading levels matter. Use one `#` document title only. Each
release is `##` and its Features / Testing / Bug Fixes subsections are
`###`, so the file remains a single well-formed OKF document.  Do not
start the body with a bare `---` line, which would be misread as
front-matter.

The project lead reviews the release notes before the release continues.
The notes are used again, word for word, for the GitHub release web-page
(step 7). They are also the source for the announcement highlights
(step 8).

---

## 5. Step 4: Update the version identifier and date

### 5.1 Version identifier and date

The package version comes from the Git tag. Hatch reads the nearest
reachable tag and writes `src/aiko_services/_version.py` during the build,
and `src/aiko_services/__init__.py` imports `__version__` from that file.
Thus only the date is a manual edit:

| File | Field | Example |
|------|-------|---------|
| `src/aiko_services/__init__.py` | `__id__` | `"2026-07-06_a"` |

**Note:** The tag *is* the version. Build from the tagged commit. If
`HEAD` is later than the tag, Hatch reports the next development version
(for example `0.8.dev329+g2d17c3318`), and the build would publish that.
Tag first, then build from a clone of the tag (see §7.1). Confirm it
with `hatch version` before the build.

---

## 6. Step 5: Tag the local and remote repository

Commit the release preparation (the `__id__` update plus release notes),
push, then tag that commit and push the tag. The tag is the version that
Hatch reports, so it must be present before the build ...

```
git add src/aiko_services/__init__.py documentation/release_notes.md
git commit    # descriptive release-preparation commit message
git push      # manual: performed by the project lead
git tag -a v0.7 -m "Release version v0.7: 2026-07-06_a"
git push origin v0.7
```

Note: the project lead always does `git push` manually. AI coding agents
prepare commits, but they never push.  The tag message repeats
the `__id__` date. Make sure that it agrees with `__init__.py` (the v0.7 tag initially
carried a typo'd date and had to be force-retagged).

---

## 7. Step 6: Build and publish the release on PyPI

### 7.1 Build — always from a fresh clone

**Sharp edge:** Hatch bundles *all* directory contents into the package,
including untracked local files.  Building v0.7 from the development
working tree produced a 36 MB wheel containing local test videos
(`data_in/`, `data_230/`, `data_231/`) and scratch back-up copies
(`pipeline.py_*`, `hyperspace.py_0`, ...).  The correct wheel is ~300 KB.
Never build from a working tree. Always build from a fresh `git clone` ...

```
git clone --branch v0.7 \
    https://github.com/geekscape/aiko_services.git aiko_services_release
cd aiko_services_release
git describe --tags   # must report "v0.7"
python3 -m venv venv
source venv/bin/activate
pip install -U pip hatch
hatch version         # must report "0.7", not a "dev" version
hatch build           # produces dist/*.whl and dist/*.tar.gz
```

### 7.2 Verify the build before publishing

```
ls -la dist/                          # wheel and sdist well under 1 MB
unzip -l dist/aiko_services-*.whl     # ~140 files: source code plus a few
                                      # small sample data files, nothing else
unzip -p dist/aiko_services-*.whl 'aiko_services/tests/*' \
    | grep -n 'aiko_services.examples'  # must print nothing: shipped tests
                                      # import only shipped packages
```

If the wheel is more than ~1 MB or contains media files or back-up
copies, the build is contaminated — do not publish it.

### 7.3 Publish — API token only

PyPI no longer supports username / password uploads (they fail with
`403 Forbidden`).  To publish needs a
[PyPI API token](https://pypi.org/manage/account/token/), preferably
scoped to the *aiko-services* project only ...

```
HATCH_INDEX_USER=__token__ HATCH_INDEX_AUTH=pypi-YOUR_API_TOKEN  \
    hatch publish dist/
```

Note: `hatch build` only builds. `hatch publish` uploads.  (The v0.6-era
ReadMe conflated the two.)

### 7.4 Verify the release is live

```
curl -s https://pypi.org/pypi/aiko-services/X.Y/json | python3 -m json.tool
```

... or simply visit `https://pypi.org/project/aiko-services/X.Y/` and
check the version, description and file sizes.

---

## 8. Step 7: Update the GitHub release web-page

Turn the pushed `vX.Y` tag into a published GitHub Release. Then the
release appears on the "Releases" page of the repository and in the
releases Atom feed. It also notifies each person who watches the
repository for releases.

Through the web interface:
[github.com/geekscape/aiko_services/releases](https://github.com/geekscape/aiko_services/releases)
→ *Draft a new release* → *Choose a tag*: select the existing `vX.Y` tag
(do not create a new one) → *Release title*: `Aiko Services vX.Y` →
paste the release's `## Release Notes vX.Y` section body from
`documentation/release_notes.md` (the Full Changelog link and the
Features / Testing / Bug Fixes subsections) → *Publish release*.

Or through the GitHub CLI, extracting the section from the release notes ...

```
gh release create vX.Y --verify-tag  \
    --title "Aiko Services vX.Y"     \
    --notes-file release_vX.Y_notes.md   # the extracted vX.Y section body
```

Notes ...

- The GitHub Release body renders standalone, so the pasted section works
  without a change. Leave the heading levels unchanged (`###` subsections)
- Do not attach the wheel / sdist as release assets — PyPI is the single
  distribution channel. The tag gives the source snapshot
- To publish a GitHub Release is outward-facing. It is done by the project
  lead, or by an agent only with explicit per-release confirmation

---

## 9. Step 8: Announce the release

Inform (a) all downstream users of Aiko Services and (b) the broader
AI + ML + Robotics community that the new release has been published.

**Audiences ...**

- Downstream users: dependent projects and repositories (for example Aiko Engine,
  Aiko Chat and other Aiko sub-systems), plus anyone installing or
  pinning the PyPI package.  GitHub Release watchers (step 7) are
  notified automatically. You contact the other known downstream users
  directly
- Community: the AI + Machine Learning + Robotics community channels
  where Aiko Services participates

**Announcement content** (draft it from `documentation/whats_new.md`,
the short form of the release notes) ...

- Version, release date and a one-sentence positioning line
- Two or three headline features (from `### Features`), plus any
  **breaking change** called out explicitly
- Upgrade command: `pip install -U aiko_services`
- Links: GitHub Release page, `documentation/release_notes.md`, PyPI
  project page and the Full Changelog compare link

**Channel list** — the project lead maintains it here. Extend it as
channels are adopted ...

| Channel | How | Status |
|---------|-----|--------|
| GitHub Release page | Automatic notification to release watchers (step 7) | operational |
| Known downstream projects (Aiko Engine, Aiko Chat, ...) | Direct message / issue to each dependent repository, with the breaking-change note | operational |
| AI + ML + Robots (Melbourne) | Organizer announcement to members through [Meetup](https://www.meetup.com/ai-ml-robots/), a discussion post, an agenda slot at the next monthly meet-up, and a news item with tutorial / Colab links on [ai-ml-robots.github.io](https://ai-ml-robots.github.io/) | operational |
| Machine Learning & AI Meetup (Melbourne) | Discussion post through [Meetup](https://www.meetup.com/machine-learning-ai-meetup/), or contact the organizers; offer a lightning talk | per release, project lead |
| MLAI AUS | Email `hi@mlai.au` for the [mlai.au](https://mlai.au/) site and newsletter; their [Meetup](https://www.meetup.com/mlai-aus/) and LinkedIn; offer a talk or a workshop at a StartSpace co-working day | per release, project lead |
| Social media (LinkedIn, Mastodon, X) | Post the short announcement variant | per release, project lead |
| World-wide developer channels (Reddit r/Python, r/robotics, r/MachineLearning; Hacker News "Show HN"; discuss.python.org *Projects*) | Post the per-channel variant. Link `documentation/getting_started.md` and the Colab notebook as the newcomer landing content | per release, project lead |
| Community meet-ups and conferences (for example Everything Open, PyCon AU, microPython meet-up Melbourne) | Mention at the next relevant session | opportunistic |
| Mailing list / chat (Discord, Slack, ...) | To be established | placeholder |

Announcements are outward-facing publications. An AI coding agent may
*draft* the announcement text. Only the project lead sends and posts it.

---

## 10. Correcting a published release

PyPI releases are **immutable by design** (an anti-supply-chain-attack
guarantee).  Once `aiko_services-0.7.tar.gz` is uploaded, that filename is
permanently reserved — deleting the release does *not* allow re-upload.

- **Never** try to overwrite or erase-and-upload-again a version
- Deleting a version outright breaks users who pinned `==X.Y` — avoid
- Metadata-only mistakes (for example a typo in the ReadMe, which becomes the
  PyPI project description): either leave it until the next release, or
  publish a post-release
- **Post-release** is the standard correction: bump `pyproject.toml` to
  `version = "X.Y.postN"`, commit, tag `vX.Y.postN`, then build and
  publish as above.  `pip install aiko_services` prefers `X.Y.postN`
  over `X.Y`. The v0.6 cycle used this heavily (`v0.6.post1` ... `post35`)
- A GitHub Release (step 7) *can* be edited after publishing — fixing its
  page text is safe and does not affect PyPI

Also note: the PyPI project page renders the description from the
*uploaded package metadata*, not from GitHub. To correct `ReadMe.md` on
GitHub does not change the PyPI page of a version already published.

---

## 11. Release checklist

0. [ ] Scope frozen: the project lead declares the release content on
       `master` complete. The freeze date becomes the release date target
1. [ ] Tests pass: `hatch run test` (25 unit tests, no broker) locally,
       GitHub Actions CI green on `master` across Python 3.9–3.14, core
       examples exercised manually
2. [ ] Documentation updated for shipping features: `concepts/`,
       `elements/`, `examples/` guides and the top-level `ReadMe.md`.
       `constitution/log.md` entry appended
3. [ ] Constitution updated with any process or design lessons —
       public lessons in `constitution/` with a `constitution/log.md`
       journal entry, private lessons in the private constitution
4. [ ] `documentation/release_notes.md` new `## Release Notes vX.Y`
       section written and reviewed by the project lead ... and OKF
       front-matter `version` and `last_updated` fields bumped
5. [ ] `__id__` updated in `src/aiko_services/__init__.py`. `__version__`
       comes from the Git tag through Hatch, and `pyproject.toml`
       holds no version number
6. [ ] Release notes OKF front-matter `version` and `last_updated` fields
       bumped (they follow the tag)
7. [ ] Committed and pushed (push is manual, by the project lead)
8. [ ] Annotated tag `vX.Y` on the release commit. The tag message date
       agrees with `__id__`. The tag is pushed, and the tag push produces
       its own green CI run
9. [ ] Fresh `git clone --branch vX.Y`, then `hatch version` reports `X.Y`
       (not a "dev" version), then `hatch build`
10. [ ] Wheel verified: well under 1 MB, source only
11. [ ] Published with `hatch publish dist/` using `__token__` + API token
12. [ ] Live release verified on pypi.org
13. [ ] GitHub Release published from the `vX.Y` tag with the release
        notes section as its body
14. [ ] Release announced to downstream users and the AI + ML + Robotics
        community per the channel list
15. [ ] Any process lessons learned folded back into this guide and the
        top-level `ReadMe.md` "Installing for package maintainers" section

---

## 12. Related documentation

- Top-level `ReadMe.md` — "Installing for package maintainers" section
  (the public, condensed form of step 6)
- `documentation/release_notes.md` — the release notes themselves
- [Testing Strategy](e_06_TestingStrategy.md) — the formal test gates
  that will back step 1 as they land
- [Claude Code Operating Guide](g_02_ClaudeCodeOperatingGuide.md) — the
  broader operating model within which releases happen

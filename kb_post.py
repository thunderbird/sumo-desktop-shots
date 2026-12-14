#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""From a numbered list in a GitHub comment to screenshots in a new comment (#8).

    uv run kb_post.py --from OWNER/REPO#N | ISSUE-OR-COMMENT-URL --app APP --profile NAME
                      [--to OWNER/REPO#N] [--locales en-US,de] [--name TITLE]
                      [--work DIR] [--allow-todo] [--dry-run]

One command does all of this:

1. Reads the numbered list (with SUMO markup, see md_to_feature.py) from the issue or comment
   given by --from, and writes a .feature file.
2. Runs the file in Thunderbird once for each locale (default en-US and de).
3. Makes one GitHub release for each locale in thunderbird/sumo-desktop-shots, with all the
   pictures and the .feature file as assets. The picture names end in a short hash of the
   picture, so that GitHub shows a new picture, not an old one it remembers.
4. Posts one comment, on the issue given by --to (default: the issue of --from), with the
   .feature file, the link of each release, and the last step's before and after pictures.

The title of the feature is the first line of the comment that is not a numbered item, without
its colon (--name replaces it). The script stops before it runs anything if an item is not a
step, unless you give --allow-todo. With --dry-run it writes the file, runs Thunderbird, and
prints the comment, but makes no release and posts nothing.

APP and NAME can also come from the environment variables TB_APP and TB_PROFILE.
"""

import hashlib
import os
import re
import subprocess
import sys
import tempfile

import md_to_feature
import tb_run
import tb_shot

LOCALES = ("en-US", "de")


def feature_title(markdown, fallback="Steps from a list"):
    """The first line that is not a numbered item, without a trailing colon."""
    for line in markdown.splitlines():
        text = line.strip().strip("#").strip().replace("**", "").rstrip(":").strip()
        if text and not md_to_feature.ITEM.match(line):
            return text
    return fallback


def short_title(title):
    """The title without a closing 'screenshot steps', for names of files and releases."""
    return re.sub(r"\s+(?:screenshot\s+)?steps$", "", title, flags=re.I).strip() or title


def source_issue(ref):
    """(repo, issue number) of an issue reference or a link of an issue or a comment."""
    ref = ref.strip()
    for pattern in (md_to_feature.ISSUE_URL, md_to_feature.ISSUE_REF):
        m = pattern.match(ref)
        if m:
            return m.group(1), int(m.group(2))
    raise ValueError(f"not an issue: {ref} (write OWNER/REPO#N or the link of an issue or a comment)")


def release_tag(repo, number, title, locale):
    """A name for the release of one locale, such as knowledgebase-issues-275-folder-pane-views-de."""
    tag = f"{tb_run.slug(repo.split('/')[-1])}-{number}-{tb_run.slug(short_title(title))}"
    return tag if locale == "en-US" else f"{tag}-{tb_run.slug(locale)}"


def asset_name(locale, picture, data):
    """The name of a picture in a release: locale, original name and a short hash of the picture."""
    stem = os.path.splitext(os.path.basename(picture))[0]
    return f"{locale}-{stem}-{hashlib.sha1(data).hexdigest()[:8]}.png"


def release_url(tag, repo=tb_shot.RELEASE_REPO):
    return f"https://github.com/{repo}/releases/tag/{tag}"


def download_url(tag, name, repo=tb_shot.RELEASE_REPO):
    return f"https://github.com/{repo}/releases/download/{tag}/{name}"


def comment_text(source_url, title, feature, version, results, last_step, repo=tb_shot.RELEASE_REPO):
    """The text of the comment. `results` is a list of dicts: locale, tag, before, after (asset
    names) and command."""
    parts = [f"Ran the steps from [this comment]({source_url}) ({title}) with "
             f"[sumo-desktop-shots](https://github.com/{repo}) on Thunderbird {version}, "
             f"in {' and '.join(r['locale'] for r in results)}. All steps passed.", "",
             "```gherkin", feature.rstrip("\n"), "```", ""]
    for r in results:
        parts += [f"**{r['locale']}**: release with all the pictures and the `.feature` file: {release_url(r['tag'], repo)}", ""]
        parts += ["```", r["command"], "```", ""]
        parts += [f"Last step, **{last_step}**:", "",
                  "| Before | After |", "|---|---|",
                  f"| ![before, {r['locale']}]({download_url(r['tag'], r['before'], repo)}) | "
                  f"![after, {r['locale']}]({download_url(r['tag'], r['after'], repo)}) |", ""]
    return "\n".join(parts).rstrip("\n") + "\n"


def last_step_text(feature):
    """The text of the last step of the last scenario."""
    steps = feature.scenarios[-1].steps[1:]
    text = steps[-1].text if steps else ""
    text = text[2:] if text.startswith("I ") else text
    return text[:1].upper() + text[1:]


def publish_release(tag, title, files, run=subprocess.run, repo=tb_shot.RELEASE_REPO, notes=""):
    """Make the release `tag` with `files` as assets. If it exists, delete the old pictures and
    upload the new files, so that a second run replaces the first."""
    seen = run(["gh", "release", "view", tag, "--repo", repo, "--json", "assets", "--jq", "[.assets[].name] | join(\"\\n\")"],
               capture_output=True, text=True, encoding="utf-8", check=False)
    paths = [path for path, _ in files]
    if seen.returncode == 0:
        keep = {name for _, name in files}
        for old in seen.stdout.split():
            if old.endswith(".png") and old not in keep:
                done = run(["gh", "release", "delete-asset", tag, old, "--repo", repo, "--yes"],
                           capture_output=True, text=True, encoding="utf-8", check=False)
                if done.returncode != 0:
                    raise RuntimeError(f"gh could not delete {old}: {done.stderr.strip()}")
        command = ["gh", "release", "upload", tag, *paths, "--repo", repo, "--clobber"]
    else:
        command = ["gh", "release", "create", tag, *paths, "--repo", repo, "--title", title, "--notes", notes]
    done = run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise RuntimeError(f"gh could not make the release {tag}: {done.stderr.strip()}")


def post_comment(repo, number, body, run=subprocess.run):
    done = run(["gh", "issue", "comment", str(number), "--repo", repo, "--body", body],
               capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise RuntimeError(f"gh could not post the comment: {done.stderr.strip()}")
    return done.stdout.strip()


def named_assets(folder, locale, feature_path):
    """[(path to upload, asset name)] for the pictures of a locale and the .feature file. A picture
    is copied to a file with its asset name, because `gh` names an asset after its file."""
    pictures = os.path.join(folder, "shots", tb_run.slug(os.path.basename(feature_path).removesuffix(".feature")), locale)
    staged, files = os.path.join(folder, f"assets-{locale}"), []
    os.makedirs(staged, exist_ok=True)
    for name in sorted(os.listdir(pictures)):
        if name.endswith(".png"):
            with open(os.path.join(pictures, name), "rb") as f:
                data = f.read()
            target = os.path.join(staged, asset_name(locale, name, data))
            with open(target, "wb") as f:
                f.write(data)
            files.append((target, os.path.basename(target)))
    copy = os.path.join(staged, os.path.basename(feature_path))
    with open(feature_path, "rb") as src, open(copy, "wb") as dst:
        dst.write(src.read())
    files.append((copy, os.path.basename(copy)))
    return files


def parse_options(argv):
    options = {}
    flags = ("--dry-run", "--allow-todo")
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            options[a] = True
        elif a in ("--from", "--to", "--app", "--profile", "--locales", "--name", "--work") and i + 1 < len(argv):
            options[a] = argv[i + 1]
            i += 1
        else:
            raise ValueError(f"not an option: {a}")
        i += 1
    return options


def main(argv=None, run=subprocess.run, say=print, runner=None):
    runner = runner or tb_run.run_feature
    try:
        options = parse_options(sys.argv[1:] if argv is None else argv)
        source = options.get("--from")
        app = options.get("--app") or os.environ.get("TB_APP")
        profile = options.get("--profile") or os.environ.get("TB_PROFILE")
        if not source or not app or not profile:
            raise ValueError("give --from, --app and --profile (or the variables TB_APP and TB_PROFILE)")
        locales = [x.strip() for x in options.get("--locales", ",".join(LOCALES)).split(",") if x.strip()]
        repo, number = source_issue(source)
        to_repo, to_number = source_issue(options["--to"]) if "--to" in options else (repo, number)
        markdown = md_to_feature.read_source({"--issue": source}, run)
        title = options.get("--name") or feature_title(markdown)
        text, count, todo = md_to_feature.feature_text(markdown, profile, title)
        if not count:
            raise ValueError("no numbered item is a step: nothing to run")
        if todo and "--allow-todo" not in options:
            raise ValueError(f"{todo} item{'s are' if todo != 1 else ' is'} not a step (see the TODO lines below). "
                             "Fix the list, or use --allow-todo to run the other steps:\n"
                             + "\n".join(line.strip() for line in text.splitlines() if "TODO" in line))
        work = options.get("--work") or tempfile.mkdtemp(prefix="kb-post-")
        os.makedirs(work, exist_ok=True)
        path = os.path.join(work, tb_run.slug(short_title(title)) + ".feature")
        try:
            tb_run.parse_feature(text, path)
        except tb_run.FeatureError as e:
            raise ValueError(str(e)) from e
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        say(f"wrote {path}: {count} steps" + (f", {todo} items skipped" if todo else ""))
        feature = tb_run.read_feature(path)
        version = tb_shot.version_of(app)
        results = []
        for locale in locales:
            say(f"Running in {locale}")
            runner(feature, path, app, os.path.join(work, "shots"), locale, say=say)
            plan = tb_run.shot_plan(feature, path, locale)
            files = named_assets(work, locale, path)
            names = {os.path.basename(p): n for p, n in files}
            last_before, last_after = (os.path.basename(plan[-2][0]), os.path.basename(plan[-1][0]))
            pick = lambda original: next(n for n in names.values() if n.startswith(f"{locale}-{os.path.splitext(original)[0]}-"))
            tag = release_tag(repo, number, title, locale)
            flag = "" if locale == "en-US" else f" --locale {locale}"
            results.append({"locale": locale, "tag": tag, "files": files, "before": pick(last_before), "after": pick(last_after),
                            "command": f"uv run tb_run.py run --app APP --out shots{flag} {os.path.basename(path)}"})
        body = comment_text(source, title, text, version, results, last_step_text(feature))
        if "--dry-run" in options:
            say("--dry-run: no release made, nothing posted. The comment would be:\n")
            say(body)
            return 0
        for r in results:
            publish_release(r["tag"], f"Screenshots for {repo.split('/')[-1]} #{number} ({short_title(title)}, {r['locale']})",
                            r["files"], run, notes=f"Pictures and the .feature file for https://github.com/{repo}/issues/{number}, "
                                                   f"made with kb_post.py on Thunderbird {version} in {r['locale']}.")
            say(f"release: {release_url(r['tag'])}")
        say(f"comment: {post_comment(to_repo, to_number, body, run)}")
    except (ValueError, RuntimeError, LookupError, OSError, tb_run.FeatureError) as e:
        print(e if str(e).strip() else repr(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # a Windows console is not UTF-8 (#22)
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

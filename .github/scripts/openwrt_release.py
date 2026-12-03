#!/usr/bin/env python3
"""Helpers for moving the overlay to a new OpenWrt point release.

sync [OLD]            make the feed revisions in profiles/openwrt-feeds.yml
                      and the release in profiles/release.yml follow the
                      revision in config.yml, from that release's
                      feeds.buildinfo; with OLD, also diff its
                      config.buildinfo against OLD's
check-patches [OLD]   apply the patch series to config.yml's revision the way
                      build.py does, regenerate it when everything applies
                      and write a Markdown report; OLD is the release the
                      patches were made against (for "git am -3")

Used by .github/workflows/verify.yml; it runs locally too. Renovate
(renovate.json) bumps the revision in config.yml.
"""

import difflib
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

base_dir = Path(__file__).resolve().parents[2]
config_file = base_dir / "config.yml"
feeds_file = base_dir / "profiles" / "openwrt-feeds.yml"
release_file = base_dir / "profiles" / "release.yml"
downloads = "https://downloads.openwrt.org/releases"
# Any target of the release carries the same feeds.buildinfo and a
# config.buildinfo with the shared options release.yml is based on.
buildinfo_target = "targets/mediatek/filogic"

work = Path(os.environ.get("OPENWRT_WORK", base_dir / "ci-work"))
report_file = Path(os.environ.get("REPORT_FILE", work / "report.md"))


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def run(cmd, cwd=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if check and p.returncode:
        die(f"{' '.join(cmd)} failed:\n{p.stdout}{p.stderr}")
    return p


def config():
    text = config_file.read_text()
    out = {}
    for key in ("repo", "branch", "revision"):
        m = re.search(rf"^{key}:\s*(\S+)\s*$", text, re.M)
        if m:
            out[key] = m.group(1)
    out["patch_folders"] = re.findall(r"^\s+-\s+(\S+)\s*$", text.split("patch_folders:", 1)[1], re.M)
    return out


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode()


def buildinfo(tag, name):
    return fetch(f"{downloads}/{tag.lstrip('v')}/{buildinfo_target}/{name}")


def sync(old=None):
    tag = config()["revision"]
    ver = tag.lstrip("v")

    # feeds.buildinfo: "src-git packages https://...packages.git^<sha>"
    revs = {}
    for line in buildinfo(tag, "feeds.buildinfo").splitlines():
        m = re.match(r"src-git\S*\s+(\S+)\s+\S+\^([0-9a-f]{40})", line)
        if m:
            revs[m.group(1)] = m.group(2)
    text = feeds_file.read_text()
    names = re.findall(r"^\s+- name:\s*(\S+)", text, re.M)
    missing = [n for n in names if n not in revs]
    if missing:
        die(f"feeds.buildinfo of {tag} has no revision for {', '.join(missing)}")
    for n in names:
        text = re.sub(
            rf"(- name:\s*{re.escape(n)}\n(?:[ \t]+\w+:.*\n)*?[ \t]+revision:\s*)[0-9a-f]{{40}}",
            rf"\g<1>{revs[n]}",
            text,
        )
    text = re.sub(r"v[\d.]+ feeds\.buildinfo", f"v{ver} feeds.buildinfo", text)
    feeds_file.write_text(text)

    text = release_file.read_text()
    text = re.sub(r'(downloads\.openwrt\.org/releases/)[\d.]+"', rf'\g<1>{ver}"', text)
    text = re.sub(r"OpenWrt [\d.]+ release", f"OpenWrt {ver} release", text)
    release_file.write_text(text)
    print(f"Feeds and release.yml follow {tag}")

    # The release config may have changed in ways release.yml has to follow.
    work.mkdir(parents=True, exist_ok=True)
    diff = []
    if old and old != tag:
        a = buildinfo(old, "config.buildinfo").splitlines()
        b = buildinfo(tag, "config.buildinfo").splitlines()
        diff = list(difflib.unified_diff(a, b, f"{old} config.buildinfo", f"{tag} config.buildinfo", lineterm=""))
        print(f"config.buildinfo {old} -> {tag}: {len(diff)} diff lines")
    (work / "config-diff.txt").write_text("\n".join(diff) + "\n" if diff else "")


def check_patches(old=None):
    cfg = config()
    tag = cfg["revision"]
    tree = work / "openwrt"
    if tree.exists():
        run(["rm", "-rf", str(tree)])
    tree.mkdir(parents=True)
    git = lambda *a, check=True: run(["git", *a], cwd=tree, check=check)  # noqa: E731

    git("init", "-q")
    git("config", "user.name", "openwrt-release-ci")
    git("config", "user.email", "ci@invalid")
    git("remote", "add", "origin", cfg["repo"])
    # Also the tag the patches were made against, so "git am -3" finds their
    # pre-image blobs like it would in build.py's full clone.
    refs = sorted({tag, old or tag})
    print(f"### Fetching {', '.join(refs)}")
    git("fetch", "-q", "--depth", "1", "--no-tags", "origin", *[f"refs/tags/{r}:refs/tags/{r}" for r in refs])
    git("checkout", "-q", "-B", cfg["branch"], tag)

    patches = []
    for folder in cfg["patch_folders"]:
        patches += sorted((base_dir / folder).glob("*.patch"), key=lambda p: p.name)

    rows, failed, three_way, upstream = [], [], [], []
    for p in patches:
        r = git("am", "-3", str(p), check=False)
        out = r.stdout + r.stderr
        if r.returncode == 0:
            if "3-way merge" in out:
                three_way.append(p.name)
                rows.append((p.name, "applied with 3-way merge"))
            else:
                rows.append((p.name, "clean"))
            continue
        git("am", "--skip", check=False)
        if "No changes" in out or "already applied" in out:
            upstream.append(p.name)
            rows.append((p.name, "already in upstream, drop it"))
        else:
            failed.append(p.name)
            conflicts = re.findall(r"^CONFLICT .*$|^error: .*$", out, re.M)
            rows.append((p.name, "**FAILED** " + "; ".join(conflicts[:3]).replace("|", "\\|")))

    ok = not failed and not upstream
    if ok:
        # Same as "build.py --update". A full clone abbreviates the index
        # lines to 8 digits, a shallow one to 7: keep the existing patches'.
        folder = base_dir / cfg["patch_folders"][0]
        for p in folder.glob("*.patch"):
            p.unlink()
        git("format-patch", "--abbrev=8", "--no-signature", "--zero-commit", "-N", f"{tag}..HEAD", "-o", str(folder))

    lines = [
        f"### Patch series on OpenWrt `{tag}`",
        "",
        f"{len(patches)} patches: {len(patches) - len(failed) - len(upstream)} applied"
        + (f" ({len(three_way)} with 3-way merge)" if three_way else "")
        + f", {len(failed)} failed, {len(upstream)} already upstream.",
        "",
    ]
    if not ok:
        lines += [
            "Some patches need manual work: run `./build.py --rebase`, resolve them in `openwrt/`, "
            "`./build.py --update` and push to this branch. Failures after the first one may only follow from it.",
            "",
        ]
    lines += ["<details><summary>Patches</summary>", "", "| Patch | Result |", "|---|---|"]
    lines += [f"| `{n}` | {s} |" for n, s in rows] + ["", "</details>"]
    diff_file = work / "config-diff.txt"
    if diff_file.is_file() and diff_file.read_text().strip():
        lines += [
            "",
            "### config.buildinfo changes",
            "",
            "Check whether `profiles/release.yml` has to follow these:",
            "",
            "<details><summary>diff</summary>",
            "",
            "```diff",
            diff_file.read_text().rstrip(),
            "```",
            "",
            "</details>",
        ]
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if ok else 1


def main():
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else (None, [])
    if cmd == "sync" and len(args) <= 1:
        sync(*args)
    elif cmd == "check-patches" and len(args) <= 1:
        sys.exit(check_patches(*args))
    else:
        die(__doc__)


if __name__ == "__main__":
    main()

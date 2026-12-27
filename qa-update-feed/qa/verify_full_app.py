#!/usr/bin/env python3
"""Check evidence from the separate full-application UpdateFeed QA run.
No process start, installation, network access, or product-file edits."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
from urllib.parse import urlparse, unquote

EXPECTED_CASES = {
    "accepted-old", "accepted-empty", "signed-near-cap",
    "signed-malformed", "bad-signature", "unsigned", "over-cap",
}
INSTALL_STATES = {"downloading", "unarchiving", "ready", "installing"}
INSTALL_ARTIFACTS = {"archive", "new", "old", "prepared.json", "journal.json"}
SHA = re.compile(r"[0-9a-f]{64}")

def require(value, message):
    if not value:
        raise ValueError(message)

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def validate_fixture(expectations, fixture):
    fixture = fixture.resolve()
    rows = json.loads(expectations.read_text())
    require(len(rows) == len(EXPECTED_CASES), "Wrong fixture count")
    require({r["case"] for r in rows} == EXPECTED_CASES, "Wrong fixture set")
    for row in rows:
        case = row["case"]
        feed, plist = fixture / f"{case}.xml", fixture / f"{case}.plist"
        require(feed.is_file() and plist.is_file(), f"{case}: missing input")
        require(feed.stat().st_size == row["feedBytes"], f"{case}: size mismatch")
        info = plistlib.loads(plist.read_bytes())
        uri = urlparse(info["SUFeedURL"])
        # Exact generated file URI, not a network hostname or a copied path.
        require(info["SUFeedURL"] == feed.resolve().as_uri() and uri.scheme == "file", f"{case}: unsafe feed URL")
        require(info["CFBundleVersion"] == "100", f"{case}: unsafe installed build")
        require(info.get("TelegramDisableUpdateChannel") is True, f"{case}: update channel active")
        content = feed.read_bytes()
        for version in re.findall(rb'sparkle:version="([^"]*)"', content):
            require(version.isdigit() and 0 < int(version) <= 100, f"{case}: newer build")
        for target in re.findall(rb'\burl="([^"]*)"', content):
            require(target.decode() == (fixture / "never-requested-archive").as_uri(), f"{case}: unintended archive target")
        require(not (fixture / "never-requested-archive").exists(), f"{case}: archive unexpectedly exists")
    return rows

def validate_evidence(rows, evidence):
    evidence = evidence.resolve()
    manifest = json.loads((evidence / "manifest.json").read_text())
    require(re.fullmatch(r"[0-9a-f]{40}", manifest.get("commit", "")), "Missing exact source commit")
    require(manifest.get("app", "") == "TelegramHost", "Wrong app target")
    require(manifest.get("source") in {"stock", "candidate"}, "Missing source label")
    require(manifest.get("offline") is True, "Egress isolation not recorded")
    for key in ("system", "swift", "rust", "programSHA256"):
        require(isinstance(manifest.get(key), str) and manifest[key], f"Missing {key}")
    require(SHA.fullmatch(manifest["programSHA256"]), "Bad program SHA")
    for row in rows:
        case = row["case"]
        result = evidence / case
        record = json.loads((result / "record.json").read_text())
        require(record.get("programBefore") == record.get("programAfter") == manifest["programSHA256"], f"{case}: program changed")
        require(record.get("plistBefore") == record.get("plistAfter") and SHA.fullmatch(record.get("plistBefore", "")), f"{case}: plist changed or missing")
        require(record.get("fixtureSHA256") == sha(row["feed"]), f"{case}: wrong feed bytes")
        require(record.get("exit") == "normal" or record.get("exit") == "terminated-after-terminal", f"{case}: app did not complete")
        require(record.get("rootIsolated") is True, f"{case}: unverified profile isolation")
        require(not set(record.get("updateArtifacts", [])) & INSTALL_ARTIFACTS, f"{case}: installation artifacts present")
        require(record.get("updateArtifacts") is not None, f"{case}: no artifact inspection")
        states = [json.loads(line) for line in (result / "states.jsonl").read_text().splitlines() if line.strip()]
        statuses = [state["status"] for state in states]
        require(not set(statuses) & INSTALL_STATES, f"{case}: unexpected installation state")
        require(statuses == ["checking", row["status"]], f"{case}: wrong states {statuses}")
        require(states[-1].get("error") == row["error"], f"{case}: wrong terminal error")
        require((result / "runtime.log").is_file() and (result / "runtime.log").stat().st_size > 0, f"{case}: missing runtime log")
        print(f"{case}: evidence checks passed")
    print(f"Validated {len(rows)} recorded cases for {manifest['source']} {manifest['commit']}; this checks evidence files, not their origin.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixtures", type=Path, required=True)
    p.add_argument("--evidence", type=Path)
    opt = p.parse_args()
    rows = validate_fixture(opt.fixtures / "expectations.json", opt.fixtures)
    print(f"{len(rows)} offline fixture definitions validated")
    if opt.evidence:
        validate_evidence(rows, opt.evidence)
if __name__ == "__main__":
    main()

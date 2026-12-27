"""Create an explicitly allowlisted, local public-ready source staging directory.

No git or network command is run. A dry run checks only listed files. Third-party
weights, private raw benchmark/trace logs, browser QA artifacts and credentials
cannot be copied by this script. Screenshots/video require separate human review
and explicit inclusion after sanitization; this script does not accept arbitrary
binary files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import zlib
from typing import Any

ROOT = Path(__file__).resolve().parent
REQUIRED = (
    ".gitignore", ".gitattributes", "LICENSE", "NOTICE.md", "README.md", "requirements.txt",
    "aftermidnight.py", "benchmark.py", "benchmark_oracle.py", "pilot.py",
    "run_pilot.py", "stage_public.py",
    "fixtures/timetable.json", "fixtures/pilot.json", "fixtures/holdout.json",
    "tests/test_core.py", "tests/test_lookup_contract.py", "tests/test_benchmark.py", "tests/test_tracing.py",
    "web/index.html", "web/app.js", "web/style.css", "web/favicon.svg", "web/README.md",
    "web/serve.py", "web/export_replay.py",
    "media/README.md", "media/assemble_story.py", "media/make_demo.py",
    "media/VOICE_ATTRIBUTION.md", "media/AfterMidnight-Demo.srt", "media/AfterMidnight-Demo.qa.json",
    "docs/index.html", "docs/app.js", "docs/style.css", "docs/favicon.svg", "docs/results.json", "docs/.nojekyll", "docs/demo.html", "docs/media/AfterMidnight-Demo.srt", "docs/media/AfterMidnight-Demo.vtt",
    "tests/test_static_replay.js",
)
BINARY = (
    "media/AfterMidnight-Demo.mp4",
    "docs/media/AfterMidnight-Demo.mp4",
    "docs/media/demo-poster.png",
    "media/figures/sentry-dashboard.png",
    "media/figures/sentry-h20-baseline.png",
    "media/figures/sentry-h20-fixed.png",
    "media/figures/sentry-h20-baseline-detail.png",
    "media/figures/sentry-h20-fixed-detail.png",
    "media/figures/sentry-h20-timeline.png",
    "media/figures/demo-h20-live.png",
    "media/figures/demo-h20-replay.png",
    "media/figures/demo-poster.png",
)
REQUIRED += BINARY
REPLAY = "web/results.json"
EXPECTED_FIXTURES = {
    "fixtures/timetable.json": "26c129c5f3b6fd02df988c504de05ce60a0ee8852f009e890f94a4e388751f18",
    "fixtures/holdout.json": "89ca92b405101850e832db088fc008f17dfdf172726fdb011247083f9a816682",
    "fixtures/pilot.json": "09a96b504248b2dc86ce5305a2c424e7c1b2e0d13ae7c48ee46a7144bc1a17d3",
}
# Heuristic checks only. Never print matched secret content, only rule + path.
SECRET_PATTERNS = {
    "sentry DSN": r"https?://[a-f0-9]{24,64}@[^\s\"'<>]*(?:sentry\.io|sentry-cdn\.com)/\d+",
    "GitHub credential": r"\b(?:gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{30,})\b",
    "API key": r"\bsk-(?:proj-)?[A-Za-z0-9_-]{30,}\b",
    "AWS key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "private-key block": r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----",
    "local personal path": r"[A-Za-z]:[\\/](?:Users[\\/]|SentryChallenge[\\/])",
    "personal email": r"\b[A-Za-z0-9._%+-]+@(?:gmail\.com|outlook\.com|yahoo\.com|hotmail\.com)\b",
    "private Sentry URL": r"https?://[a-z0-9-]+\.sentry\.io/(?:organizations/|issues/|performance/|explore/)",
}
PRIVATE_KEYS = {"trace_id", "span_id", "parent_span_id", "conversation_id", "dsn",
                "auth_token", "api_key", "password", "headers", "cookies",
                "environment", "raw_response", "raw_messages", "file_path"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_allowed(name: str) -> bytes:
    path = ROOT / name
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
        raise ValueError(f"Missing or nonlocal allowlisted file: {name}")
    if any((ROOT / Path(*Path(name).parts[:i])).is_symlink()
           for i in range(1, len(Path(name).parts))):
        raise ValueError(f"Symlink in allowlisted path: {name}")
    if path.stat().st_size > 10_000_000:
        raise ValueError(f"Unexpectedly large allowlisted file: {name}")
    return path.read_bytes()


def _scan_text(name: str, data: bytes) -> None:
    text = data.decode("utf-8-sig")
    for label, pat in SECRET_PATTERNS.items():
        if re.search(pat, text, re.I):
            raise ValueError(f"Suspected {label} in {name}; review privately")


def _walk_keys(value: Any) -> None:
    if isinstance(value, dict):
        common = PRIVATE_KEYS.intersection(k.lower() for k in value)
        if common:
            raise ValueError(f"Public replay contains denied field name(s): {sorted(common)}")
        for item in value.values():
            _walk_keys(item)
    elif isinstance(value, list):
        for item in value:
            _walk_keys(item)


def _check_replay(data: bytes, fixtures: bytes) -> None:
    report = json.loads(data)
    frozen = {c["case_id"]: c for c in json.loads(fixtures)["cases"]}
    if report.get("complete") is not True or report.get("synthetic_data") is not True:
        raise ValueError("Replay is not a completed synthetic report")
    rows = report.get("rows")
    if not isinstance(rows, list) or len(rows) != 2 * len(frozen):
        raise ValueError("Replay must contain exactly 48 rows from the frozen 24 cases")
    pairs = set()
    for row in rows:
        case = frozen.get(row.get("case_id"))
        if case is None or row.get("question") != case["question"] or row.get("expected") != case["expected"]:
            raise ValueError("Replay includes a nonfixture case or label")
        v = row.get("variant")
        if v not in ("baseline", "fixed", "improved"):
            raise ValueError("Unexpected variant")
        key = (row["case_id"], "fixed" if v == "improved" else v)
        if key in pairs:
            raise ValueError("Duplicate replay trial")
        pairs.add(key)
    _walk_keys(report)


def _check_png(name: str, data: bytes) -> None:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Invalid PNG: {name}")
    i = 8
    seen = set()
    while i < len(data):
        if i + 12 > len(data):
            raise ValueError(f"Truncated PNG: {name}")
        n = struct.unpack(">I", data[i:i+4])[0]
        kind = data[i+4:i+8]
        if i + n + 12 > len(data):
            raise ValueError(f"Truncated PNG data: {name}")
        payload = data[i+8:i+8+n]
        crc = struct.unpack(">I", data[i+8+n:i+12+n])[0]
        if zlib.crc32(kind+payload) & 0xffffffff != crc:
            raise ValueError(f"PNG CRC mismatch: {name}")
        seen.add(kind)
        i += n + 12
    if seen.intersection({b"tEXt", b"zTXt", b"iTXt", b"eXIf"}):
        raise ValueError(f"Private metadata may be present in PNG: {name}")
    if not {b"IHDR", b"IDAT", b"IEND"}.issubset(seen):
        raise ValueError(f"PNG missing required chunks: {name}")


def _check_final_assets(files: dict[str, bytes]) -> None:
    for name in BINARY:
        if name.endswith(".png"):
            _check_png(name, files[name])
    qa = json.loads(files["media/AfterMidnight-Demo.qa.json"])
    _walk_keys(qa)
    video = files["media/AfterMidnight-Demo.mp4"]
    if video[4:8] != b"ftyp" or qa.get("mp4_sha256") != digest(video):
        raise ValueError("Reviewed demo video hash or container mismatch")
    if qa.get("full_decode") is not True or not 60 <= qa.get("seconds", 0) <= 120:
        raise ValueError("Reviewed demo video lacks decode/duration confirmation")
    actual_hashes = {digest(files[n]) for n in BINARY if n.endswith(".png")}
    for picture in qa["pictures"]:
        if picture.get("image_sha256") and picture["image_sha256"] not in actual_hashes:
            raise ValueError("Reviewed video scene references an unrecognized figure")
    if files["docs/media/AfterMidnight-Demo.mp4"] != video:
        raise ValueError("Pages MP4 is not the exact reviewed video")
    if files["docs/media/demo-poster.png"] != files["media/figures/demo-poster.png"]:
        raise ValueError("Pages poster differs from reviewed poster")
    if files["docs/media/AfterMidnight-Demo.srt"] != files["media/AfterMidnight-Demo.srt"]:
        raise ValueError("Pages captions differ from reviewed SRT")
    vtt = files["docs/media/AfterMidnight-Demo.vtt"].decode("utf-8")
    if not vtt.startswith("WEBVTT"):
        raise ValueError("Pages captions are not WebVTT")
    for name in ("app.js", "style.css", "favicon.svg", "results.json"):
        if files["docs/"+name] != files["web/"+name]:
            raise ValueError(f"Static replay file differs from reviewed source: {name}")
    if b'data-aftermidnight-mode="static"' not in files["docs/index.html"]:
        raise ValueError("Static site is not marked read-only")
    if b'data-aftermidnight-mode="static"' in files["web/index.html"]:
        raise ValueError("Local live demo incorrectly marked static")
    if files["docs/.nojekyll"]:
        raise ValueError("Expected empty .nojekyll")


def gather(require_results: bool = False) -> dict[str, bytes]:
    names = list(REQUIRED)
    if (ROOT / REPLAY).is_file():
        names.append(REPLAY)
    elif require_results:
        raise ValueError("Complete and export the measured replay before final staging")
    files = {}
    for name in names:
        data = read_allowed(name)
        if name not in BINARY:
            _scan_text(name, data)
        if name in EXPECTED_FIXTURES and digest(data) != EXPECTED_FIXTURES[name]:
            raise ValueError(f"Frozen fixture hash mismatch: {name}")
        files[name] = data
    if REPLAY in files:
        _check_replay(files[REPLAY], files["fixtures/holdout.json"])
    _check_final_assets(files)
    return files


def stage(files: dict[str, bytes], dest: Path) -> None:
    dest = dest.expanduser().resolve()
    if dest == ROOT or dest.is_relative_to(ROOT) or ROOT.is_relative_to(dest):
        raise ValueError("Destination must be a new directory outside the source repository")
    if dest.exists():
        raise FileExistsError("Destination already exists; choose a new staging directory")
    dest.mkdir(parents=True, exist_ok=False)
    manifest = []
    for name, data in files.items():
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if digest(path.read_bytes()) != digest(data):
            raise RuntimeError(f"Staged file checksum mismatch: {name}")
        manifest.append(f"{digest(data)}  {name}")
    manifest_text = "\n".join(sorted(manifest)) + "\n"
    (dest / "MANIFEST.sha256").write_text(manifest_text, encoding="utf-8")
    print(f"Staged {len(files)} allowlisted files, plus SHA-256 manifest: {dest.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-results", action="store_true",
                        help="Require complete sanitized replay before final staging")
    parser.add_argument("--dest", type=Path,
                        help="Optional new sibling staging directory; omit for check only")
    args = parser.parse_args()
    files = gather(args.require_results)
    print(f"Validated {len(files)} explicitly allowlisted public files")
    print(f"Sanitized benchmark replay included: {REPLAY in files}")
    print("No account keys, raw traces, private logs, model weights or runtime binaries selected; reviewed demo media only.")
    if args.dest:
        stage(files, args.dest)
    else:
        print("Check only; no destination written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

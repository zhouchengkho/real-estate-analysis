"""Keep the paid API responses for posterity: copy cache/*.json into data/api_archive/ (scrubbed, minified, gzipped) so they can be committed.

The raw cache is gitignored because responses embed Google Street View URLs with an API key and signature. Those are removed here (nothing
in the pipeline reads them). `--restore` copies archived responses back into cache/ for any file that is missing, so a fresh clone can rerun
with `--offline` and spend no credits (cache lifetimes still apply: an expired file is re-fetched on a normal run).

Run: python3 -I tools/archive_cache.py            (archive)
     python3 -I tools/archive_cache.py --restore  (restore)
"""
import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE, ARCHIVE = ROOT / "cache", ROOT / "data" / "api_archive"
SECRET_RE = re.compile(r"([?&](?:key|signature)=)[A-Za-z0-9_%=-]+")


def scrub(text):
    """Blank API keys and URL signatures out of any URL in `text`."""
    return SECRET_RE.sub(r"\1REDACTED", text)


def archive():
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for path in sorted(CACHE.glob("*.json")):
        text = scrub(path.read_text())
        compact = json.dumps(json.loads(text), separators=(",", ":"))
        (ARCHIVE / f"{path.name}.gz").write_bytes(gzip.compress(compact.encode(), mtime=0))
    print(f"archived {len(list(CACHE.glob('*.json')))} files to {ARCHIVE}")


def restore():
    CACHE.mkdir(exist_ok=True)
    restored = 0
    for path in sorted(ARCHIVE.glob("*.json.gz")):
        target = CACHE / path.name[:-3]
        if not target.exists():
            target.write_text(gzip.decompress(path.read_bytes()).decode())
            restored += 1
    print(f"restored {restored} files into {CACHE}")


if __name__ == "__main__":
    restore() if "--restore" in sys.argv else archive()

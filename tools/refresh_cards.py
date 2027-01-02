#!/usr/bin/env python3
"""Refresh the Nuvio folder card images in this repo from TMDB.

Runs inside a checkout of this repo (locally or in GitHub Actions, macOS only:
the renderers use CoreGraphics/CoreText and `sips`).

  TMDB_API_KEY=... python3 tools/refresh_cards.py [--only actors/vijay,regional/tamil] [--force]

What it does, per card listed in tools/cards.json:
  * actors / directors: look up the person's current TMDB profile photo.
  * regional: pick the backdrop of the most popular recent film in that language
    (India card: most popular film from India not already used by a language card).
If the TMDB source image is the same one the card was last built from
(tools/card_sources.json), the card is left untouched. Otherwise the normal and
hover images are rendered into a scratch dir, validated (JPEG, exact size,
non-trivial file size) and only then moved over the existing files, keeping the
same file names. Any failure leaves the old images in place and moves on.
Each card's new normal and hover image are compared before they replace the live
files; a card whose pair shows different pictures keeps its old images and the
run goes on with the rest. A last pass checks every card in the repo and puts any
mismatched pair back to the last committed version. --check runs only that
comparison (and fails if any pair differs).

It never commits; the workflow commits only when files changed.
"""

import argparse
import datetime
import json
import os
import shutil
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
BIN_DIR = os.path.join(TOOLS, "bin")
SOURCES_FILE = os.path.join(TOOLS, "card_sources.json")

TMDB_API = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p"
CORAL = ("228", "103", "103")
JPEG_QUALITY = "82"
# A normal/hover pair further apart than this (0-255 scale) is two different pictures.
PAIR_MAX_DISTANCE = 12

# kind -> (width, height, minimum plausible JPEG size in bytes)
EXPECTED = {
    "actors": (1000, 1500, 40_000),
    "directors": (1000, 1500, 40_000),
    "regional": (2560, 1440, 100_000),
}
PERSON_SUBTITLE = {"actors": "FEATURED FILMOGRAPHY", "directors": "DIRECTOR"}
REQUIRED_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]

KEY = os.environ.get("TMDB_API_KEY", "").strip()

# Python 3.13+ enables VERIFY_X509_STRICT by default, which rejects the root
# certificates of some TLS-inspecting proxies. Chain verification stays on.
SSL_CTX = ssl.create_default_context()
SSL_CTX.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)


def log(*a):
    print(*a, flush=True)


def scrub(msg):
    msg = str(msg)
    return msg.replace(KEY, "***") if KEY else msg


def http_get(url, headers=None, timeout=30, retries=3):
    h = {"User-Agent": "nuvio-cards-refresh/2.0", "Accept": "*/*"}
    h.update(headers or {})
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                break
        except Exception as e:  # network / timeout
            last = e
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(scrub(last))


def tmdb(path, **params):
    headers = {"Accept": "application/json"}
    if KEY.startswith("eyJ"):  # v4 read access token
        headers["Authorization"] = f"Bearer {KEY}"
    else:  # v3 API key
        params["api_key"] = KEY
    url = f"{TMDB_API}/{path}?{urllib.parse.urlencode(params)}"
    return json.loads(http_get(url, headers=headers, timeout=20))


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout


def image_info(path):
    """(format, width, height) via sips, or None."""
    try:
        out = run(["sips", "-g", "format", "-g", "pixelWidth", "-g", "pixelHeight", path])
    except RuntimeError:
        return None
    vals = {}
    for line in out.splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            vals[k.strip()] = v.strip()
    try:
        return vals.get("format"), int(vals["pixelWidth"]), int(vals["pixelHeight"])
    except (KeyError, ValueError):
        return None


def build_tools():
    """Compile the Swift renderers into tools/bin if missing or stale."""
    os.makedirs(BIN_DIR, exist_ok=True)
    bins = {}
    for name in ("card_gen", "card_gen_landscape", "card_border"):
        src = os.path.join(TOOLS, f"{name}.swift")
        out = os.path.join(BIN_DIR, name)
        if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(src):
            log(f"compiling {name}.swift")
            run(["xcrun", "swiftc", "-O", src, "-o", out])
        bins[name] = out
    return bins


def split_two_lines(name):
    parts = name.split(" ", 1)
    return (parts[0], "") if len(parts) == 1 else (parts[0], parts[1])


def download_source(url, dest, min_w, min_h):
    data = http_get(url, timeout=60)
    if len(data) < 2_000:
        raise RuntimeError(f"source too small ({len(data)} bytes)")
    with open(dest, "wb") as fh:
        fh.write(data)
    info = image_info(dest)
    if not info or info[0] not in ("jpeg", "png", "webp"):
        raise RuntimeError(f"source is not an image: {info}")
    if info[1] < min_w or info[2] < min_h:
        raise RuntimeError(f"source too small: {info[1]}x{info[2]}")


def _thumb(path, scratch):
    """Centre 70% of an image, shrunk to a tiny RGB grid, for comparing two cards."""
    info = image_info(path)
    if not info:
        raise RuntimeError(f"cannot read {os.path.basename(path)}")
    _, w, h = info
    tw, th = (32, 18) if w > h else (16, 24)
    out = os.path.join(scratch, f"thumb_{abs(hash(path))}.bmp")
    run(["sips", "-s", "format", "bmp", "-c", str(int(h * 0.7)), str(int(w * 0.7)), path, "--out", out])
    run(["sips", "-z", str(th), str(tw), out])
    b = open(out, "rb").read()
    off = struct.unpack_from("<I", b, 10)[0]
    bw, bh = struct.unpack_from("<ii", b, 18)
    bpp = struct.unpack_from("<H", b, 28)[0]
    step, row = bpp // 8, ((bw * bpp + 31) // 32) * 4
    return [b[off + y * row + x * step: off + y * row + x * step + 3]
            for y in range(abs(bh)) for x in range(bw)]


def pair_distance(a, b, scratch):
    """Mean per-channel difference (0-255) of the centres of two images. The hover card
    is the normal card plus a glow at the edges, so a matching pair scores ~0; two
    different backdrops or photos score 30+."""
    ta, tb = _thumb(a, scratch), _thumb(b, scratch)
    return sum(abs(p - q) for x, y in zip(ta, tb) for p, q in zip(x, y)) / (len(ta) * 3)


def check_pairs(cards, scratch):
    """Guardrail: every card's normal and hover image must show the same picture.
    Returns the list of mismatched card keys."""
    bad = []
    for kind in ("actors", "directors", "regional"):
        for entry in cards[kind]:
            base = os.path.join(REPO, kind, f"{entry['slug']}.jpg")
            hover = os.path.join(REPO, f"{kind}_hover", f"{entry['slug']}.jpg")
            if not (os.path.exists(base) and os.path.exists(hover)):
                continue
            d = pair_distance(base, hover, scratch)
            if d > PAIR_MAX_DISTANCE:
                bad.append(f"{kind}/{entry['slug']} ({d:.0f})")
    return bad


def render_card(kind, slug, src_img, text_args, bins, scratch):
    """Render normal + hover JPEGs into scratch and validate them. Returns both paths."""
    base_png = os.path.join(scratch, f"{slug}.png")
    hover_png = os.path.join(scratch, f"{slug}_hover.png")
    base_jpg = os.path.join(scratch, f"{slug}.jpg")
    hover_jpg = os.path.join(scratch, f"{slug}_hover.jpg")
    if kind == "regional":
        run([bins["card_gen_landscape"], src_img, base_png, *text_args])
        run([bins["card_border"], base_png, hover_png, *CORAL, "40", "10"])
    else:
        run([bins["card_gen"], src_img, base_png, *text_args])
        run([bins["card_border"], base_png, hover_png, *CORAL, "16", "4"])
    for png, jpg in ((base_png, base_jpg), (hover_png, hover_jpg)):
        run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", JPEG_QUALITY, png, "--out", jpg])
    w, h, min_bytes = EXPECTED[kind]
    for jpg in (base_jpg, hover_jpg):
        info = image_info(jpg)
        size = os.path.getsize(jpg) if os.path.exists(jpg) else 0
        if info != ("jpeg", w, h) or size < min_bytes:
            raise RuntimeError(f"invalid output {os.path.basename(jpg)}: {info}, {size} bytes")
    return base_jpg, hover_jpg


def install(kind, slug, base_jpg, hover_jpg):
    """Move validated images over the live files (same names). Returns True if bytes changed."""
    changed = False
    for src, folder in ((base_jpg, kind), (hover_jpg, f"{kind}_hover")):
        dest = os.path.join(REPO, folder, f"{slug}.jpg")
        with open(src, "rb") as a:
            new = a.read()
        old = open(dest, "rb").read() if os.path.exists(dest) else None
        if new != old:
            tmp = dest + ".tmp"
            with open(tmp, "wb") as fh:
                fh.write(new)
            os.replace(tmp, dest)
            changed = True
    return changed


def person_source(entry):
    person = tmdb(f"person/{entry['person_id']}")
    path = person.get("profile_path")
    if not path:
        raise RuntimeError("no profile_path on TMDB")
    return path


def regional_source(entry, used):
    today = datetime.date.today()
    params = {
        "sort_by": "popularity.desc",
        "include_adult": "false",
        "include_video": "false",
        "primary_release_date.gte": (today - datetime.timedelta(days=365)).isoformat(),
        "primary_release_date.lte": today.isoformat(),
        "vote_count.gte": "5",
    }
    if entry.get("original_language"):
        params["with_original_language"] = entry["original_language"]
    if entry.get("origin_country"):
        params["with_origin_country"] = entry["origin_country"]
    res = tmdb("discover/movie", **params).get("results") or []
    for film in res:
        bd = film.get("backdrop_path")
        if bd and bd not in used:
            return bd, film.get("title") or film.get("original_title") or ""
    raise RuntimeError("no popular film with a backdrop")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma list of kind/slug to process, e.g. actors/vijay,regional/tamil")
    ap.add_argument("--force", action="store_true", help="re-render even if the TMDB source is unchanged")
    ap.add_argument("--check", action="store_true",
                    help="only check that every normal/hover pair matches, change nothing")
    args = ap.parse_args()
    if args.check:
        with open(os.path.join(TOOLS, "cards.json")) as fh:
            cards = json.load(fh)
        with tempfile.TemporaryDirectory(prefix="nuvio-cards-") as scratch:
            bad = check_pairs(cards, scratch)
        if bad:
            sys.exit("normal and hover images differ for: " + ", ".join(bad))
        log("all normal/hover pairs match")
        return

    if not KEY:
        sys.exit("TMDB_API_KEY is not set")
    if sys.platform != "darwin":
        sys.exit("macOS is required (CoreGraphics, CoreText, sips)")
    for f in REQUIRED_FONTS:
        if not os.path.exists(f):
            sys.exit(f"missing font {f}; cards would render in a fallback font")

    only = {s.strip() for s in args.only.split(",") if s.strip()}
    with open(os.path.join(TOOLS, "cards.json")) as fh:
        cards = json.load(fh)
    with open(SOURCES_FILE) as fh:
        sources = json.load(fh)
    old_sources = json.loads(json.dumps(sources))

    bins = build_tools()
    stats = {"updated": 0, "unchanged": 0, "failed": 0}
    used_backdrops = set()
    changed_keys = set()

    with tempfile.TemporaryDirectory(prefix="nuvio-cards-") as scratch:
        for kind in ("actors", "directors", "regional"):
            for entry in cards[kind]:
                slug = entry["slug"]
                key = f"{kind}/{slug}"
                if only and key not in only:
                    if kind == "regional" and key in sources:
                        used_backdrops.add(sources[key]["source"])
                    continue
                try:
                    if not os.path.exists(os.path.join(REPO, kind, f"{slug}.jpg")):
                        raise RuntimeError("card not in repo; refusing to create new paths")
                    if kind == "regional":
                        src_path, film = regional_source(entry, used_backdrops)
                        used_backdrops.add(src_path)
                        img_url = f"{TMDB_IMG}/w1280{src_path}"
                        text_args = [entry["title"], entry["subtitle"]]
                        min_w, min_h = 780, 400
                    else:
                        src_path = person_source(entry)
                        film = ""
                        img_url = f"{TMDB_IMG}/h632{src_path}"
                        l1, l2 = split_two_lines(entry["name"].upper())
                        text_args = [l1, l2, PERSON_SUBTITLE[kind]]
                        min_w, min_h = 200, 300

                    if not args.force and sources.get(key, {}).get("source") == src_path:
                        stats["unchanged"] += 1
                        log(f"same   {key}")
                        continue

                    src_img = os.path.join(scratch, f"src_{kind}_{slug}")
                    download_source(img_url, src_img, min_w, min_h)
                    base_jpg, hover_jpg = render_card(kind, slug, src_img, text_args, bins, scratch)
                    # Guardrail, per card: the new normal and hover image must show the
                    # same picture, or this card keeps last week's pair (others go ahead).
                    d = pair_distance(base_jpg, hover_jpg, scratch)
                    if d > PAIR_MAX_DISTANCE:
                        raise RuntimeError(f"new normal and hover images differ ({d:.0f}); kept the old pair")
                    changed = install(kind, slug, base_jpg, hover_jpg)
                    sources[key] = {"source": src_path, **({"film": film} if film else {})}
                    stats["updated" if changed else "unchanged"] += 1
                    if changed:
                        changed_keys.add(key)
                    log(f"{'NEW   ' if changed else 'same   '}{key}  <- {src_path} {film}".rstrip())
                except Exception as e:
                    stats["failed"] += 1
                    log(f"KEEP   {key}: {scrub(e)}")
                time.sleep(0.05)

        # Final guardrail over every card in the repo: any pair that doesn't match is put
        # back to the last committed version (both images), so it can never be published.
        # Every other card is kept.
        for item in check_pairs(cards, scratch):
            key = item.split(" ")[0]
            kind, slug = key.split("/")
            files = [f"{kind}/{slug}.jpg", f"{kind}_hover/{slug}.jpg"]
            restored = subprocess.run(["git", "-C", REPO, "checkout", "HEAD", "--", *files],
                                      capture_output=True).returncode == 0
            changed_keys.discard(key)
            if key in old_sources:
                sources[key] = old_sources[key]
            else:
                sources.pop(key, None)
            stats["failed"] += 1
            log(f"KEEP   {key}: normal and hover images differ {item.split(' ', 1)[1]}; "
                + ("put back to the last published pair" if restored else "COULD NOT RESTORE"))
            if not restored:
                sys.exit(f"{key}: mismatched pair could not be restored; nothing should be committed")

    with open(SOURCES_FILE, "w") as fh:
        json.dump(sources, fh, indent=2, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    if changed_keys:
        log("changed: " + ", ".join(sorted(changed_keys)))

    log(f"\nupdated={stats['updated']} unchanged={stats['unchanged']} failed={stats['failed']}")
    if stats["failed"] and not stats["updated"] and not stats["unchanged"]:
        sys.exit("every card failed; check TMDB_API_KEY / network")


if __name__ == "__main__":
    main()

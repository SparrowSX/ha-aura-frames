#!/usr/bin/env python3
"""Ask the Aura cloud, in every way we know of, which photo is on the glass.

Three earlier attempts read a field that looked like the answer and was not.
This one does not read a field and build on it: it asks whether such a field
exists at all, and it writes NOTHING -- every request is a GET, except the
single POST that opens the session.

Three phases:

    endpoints   Candidate paths that would carry a "now playing" answer if the
                API had one. The app's own API, recovered from the Android
                client, has none; this is the live counter-check that they
                really are not there. Prints the status code per path.

    includes    GET /frames/{id}.json takes include_* flags, and only three
                are known (include_recent_assets, include_current_print_set,
                include_shared_albums). This asks for a few more by name and
                reports any top-level key that appears or disappears.

    watch       Polls the frame and prints every impression-related field each
                time one of them changes, with the wall-clock time. Run this
                with the frame switched on and write down what the glass shows
                and when. A field that tracks the slideshow has to move within
                seconds of the picture changing; one that moves at some other
                moment, or not at all, is not the answer.

Usage:

    export AURA_EMAIL='du@example.com'
    export AURA_PASSWORD='...'          # ein fuehrendes Leerzeichen haelt es
                                        # aus der Shell-History heraus
    .venv/bin/python scripts/probe_now_playing.py --watch-minutes 20

Credentials are read from the environment and never printed. Nothing about
the session (token, user id, signed URLs) is printed either.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.aura_frames.api import (  # noqa: E402
    AuraApiError,
    AuraAuthError,
    AuraClient,
)

# Every probe goes through _send, not _request: _request answers a rejected
# session by logging in again, and each extra login is what sends the frame
# back to its pairing screen. A 401 on a path that does not exist must stay a
# printed line, not a new session.
FAILURES = (AuraApiError, AuraAuthError)

# Paths that would plausibly answer "what is on the glass". None of these
# appears in the API the Android app uses; asking is how we find out whether
# the server has them anyway.
CANDIDATE_PATHS = (
    "/frames/{id}/impressions.json",
    "/frames/{id}/impressions",
    "/frames/{id}/current.json",
    "/frames/{id}/current_asset.json",
    "/frames/{id}/now_playing.json",
    "/frames/{id}/playing.json",
    "/frames/{id}/playback.json",
    "/frames/{id}/status.json",
    "/frames/{id}/state.json",
    "/frames/{id}/display.json",
    "/frames/{id}/queue.json",
    "/impressions.json",
)

# include_* flags to try on the frame endpoint, beyond the three the app is
# known to send.
CANDIDATE_INCLUDES = (
    "include_impressions",
    "include_last_impression",
    "include_last_asset",
    "include_current_asset",
    "include_playback",
)

# Everything in the frame record that has ever looked like it might follow the
# slideshow. Watched together so that a value that moves can be told apart
# from one that only differs from the others.
WATCHED = (
    "last_impression_at",
    "last_impression.id",
    "last_impression.asset_id",
    "last_impression.viewed_at",
    "last_impression.created_at",
    "last_asset.id",
    "representative_asset.id",
    "updated_at",
    "handled_at",
    "frame_environment.last_online_at",
)

# The photo most recently delivered to the frame. The whole question the watch
# phase settles is whether `last_impression.asset_id` says anything beyond
# this: it was measured equal to it, and a frame that begins each slideshow
# with its newest photo would make the two agree at every switch-on without
# the API knowing a thing about the glass.
NEWEST_PATHS = (
    "last_feed_item.assets.0.id",
    "recent_assets.0.id",
)


def dig(data: Any, path: str) -> Any:
    """Return the value at a dotted path, or None.

    A numeric part indexes a list, so ``last_feed_item.assets.0.id`` reaches
    the first asset of the feed item.
    """
    current = data
    for part in path.split("."):
        if part.isdigit():
            if not isinstance(current, list) or len(current) <= int(part):
                return None
            current = current[int(part)]
            continue
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def short(value: Any) -> str:
    """Return the first block of a UUID, enough to tell photos apart."""
    text = str(value)
    return text.split("-", 1)[0] if "-" in text else text


def shape(body: Any, *, limit: int = 220) -> str:
    """Describe a response body without printing anything sensitive."""
    if isinstance(body, dict):
        return "keys: " + ", ".join(sorted(body)[:12])
    if isinstance(body, list):
        return f"list of {len(body)}"
    text = str(body)
    return text[:limit]


def now() -> str:
    """Return the local wall-clock time, to compare against the glass."""
    return datetime.now().strftime("%H:%M:%S")


async def probe_triggers(client: AuraClient, frame_id: str) -> None:
    """Find out which request makes the frame report the photo it is showing.

    Opening the Aura app on the phone put the running photo into Home
    Assistant within seconds, so the record can carry it -- something the app
    does prompts the frame to report, and our poll does not. This tries the
    calls the app makes on open, one at a time, and reads the frame record
    before and after each one. Every call here is a GET.

    What counts as the answer: `viewed_at` jumping from months ago to a
    minute ago. A merely different asset id is not enough -- an arbitrary old
    impression differs from another arbitrary old impression too, which is
    what fooled two earlier attempts.
    """
    print("\n=== Phase 0: Was stupst den Rahmen an? ===")

    async def reading() -> tuple[Any, Any, float | None]:
        """Return the reported asset, its viewed_at, and its age in hours."""
        frame = await client.get_frame(frame_id, ensure_schedule=False)
        impression = frame.get("last_impression") or {}
        viewed = impression.get("viewed_at") or impression.get("created_at")
        age = None
        if isinstance(viewed, str):
            try:
                seen = datetime.fromisoformat(viewed.replace("Z", "+00:00"))
            except ValueError:
                pass
            else:
                age = (datetime.now(timezone.utc) - seen).total_seconds() / 3600
        return impression.get("asset_id"), viewed, age

    def say(label: str, reading_: tuple[Any, Any, float | None]) -> None:
        asset, viewed, age = reading_
        alter = f"{age:.1f} h alt" if age is not None else "ohne Zeit"
        print(f"  {label:34s} {short(asset)}  gemeldet {viewed}  ({alter})")

    say("vorher", await reading())

    # The calls the app plausibly makes when it opens, cheapest first. The
    # list endpoint is the interesting one: it is what the app reads for its
    # frame overview, and it is the one our poll stopped making.
    triggers = (
        ("GET /frames.json", "/frames.json", None),
        (
            "GET /frames.json (App-Flags)",
            "/frames.json",
            {
                "include_recent_assets": "true",
                "include_shared_albums": "true",
                "include_current_print_set": "true",
            },
        ),
        (f"GET /frames/{{id}}/assets.json", f"/frames/{frame_id}/assets.json", None),
        (
            f"GET /frames/{{id}}/activities.json",
            f"/frames/{frame_id}/activities.json",
            None,
        ),
    )

    for label, path, params in triggers:
        try:
            await client._send("GET", path, params=params)  # noqa: SLF001
        except FAILURES as err:
            print(f"  {label:34s} -> {err}")
            continue
        print(f"  {label}")
        for pause in (3, 20):
            await asyncio.sleep(pause)
            say(f"  nach {pause} s", await reading())


async def probe_endpoints(client: AuraClient, frame_id: str) -> None:
    """Ask for each candidate path and report what the server says."""
    print("\n=== Phase 1: Kandidaten-Endpunkte (nur GET) ===")
    for template in CANDIDATE_PATHS:
        path = template.format(id=frame_id)
        try:
            body = await client._send("GET", path)  # noqa: SLF001
        except FAILURES as err:
            print(f"  {path:42s} -> {err}")
        else:
            print(f"  {path:42s} -> 200, {shape(body)}")
        await asyncio.sleep(0.5)


async def probe_includes(client: AuraClient, frame_id: str) -> None:
    """Ask the frame endpoint for extra includes and diff the key set."""
    print("\n=== Phase 2: unbekannte include_-Parameter ===")
    try:
        base = await client._send(  # noqa: SLF001
            "GET", f"/frames/{frame_id}.json"
        )
    except FAILURES as err:
        print(f"  Grundabruf schlug fehl: {err}")
        return

    base_frame = AuraClient._extract_frame(base)  # noqa: SLF001
    base_keys = set(base_frame)
    print(f"  Grundabruf ohne Parameter: {len(base_keys)} Felder")

    for flag in CANDIDATE_INCLUDES:
        try:
            body = await client._send(  # noqa: SLF001
                "GET", f"/frames/{frame_id}.json", params={flag: "1"}
            )
        except FAILURES as err:
            print(f"  {flag:26s} -> {err}")
            continue
        frame = AuraClient._extract_frame(body)  # noqa: SLF001
        added = sorted(set(frame) - base_keys)
        removed = sorted(base_keys - set(frame))
        if added or removed:
            print(f"  {flag:26s} -> NEU: {added} FEHLT: {removed}")
        else:
            print(f"  {flag:26s} -> unveraendert ({len(frame)} Felder)")
        await asyncio.sleep(0.5)


async def save_thumbnail(
    session: aiohttp.ClientSession, asset: Any, folder: Path, label: str
) -> str | None:
    """Save an asset's thumbnail so the sequence can be compared afterwards.

    A UUID cannot be held against a photo on the glass; a picture can. The
    file name carries the time and the start of the asset id, so the saved
    sequence can be laid next to what the frame actually showed.
    """
    if not isinstance(asset, dict):
        return None
    url = asset.get("thumbnail_url")
    if not isinstance(url, str) or not url:
        return None
    target = folder / f"{label}-{short(asset.get('id'))}.jpg"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                return None
            target.write_bytes(await resp.read())
    except (aiohttp.ClientError, TimeoutError, OSError):
        return None
    return target.name


async def watch(
    client: AuraClient,
    frame_id: str,
    minutes: int,
    interval: int,
    folder: Path | None,
) -> None:
    """Poll the frame and print the watched fields whenever one changes."""
    print(f"\n=== Phase 3: beobachten, {minutes} min, alle {interval} s ===")
    print("Notiere mit, wann auf dem Glas ein neues Foto erscheint.")
    if folder is not None:
        folder.mkdir(parents=True, exist_ok=True)
        print(f"Vorschaubilder der gemeldeten Fotos: {folder}")
    print()

    previous: dict[str, Any] = {}
    deadline = asyncio.get_running_loop().time() + minutes * 60
    polls = 0
    saved = 0

    while asyncio.get_running_loop().time() < deadline:
        try:
            frame = await client.get_frame(frame_id, ensure_schedule=False)
        except FAILURES as err:
            print(f"{now()}  Abruf schlug fehl: {err}")
            await asyncio.sleep(interval)
            continue

        polls += 1
        current = {path: dig(frame, path) for path in WATCHED}
        for path in NEWEST_PATHS:
            current[path] = dig(frame, path)

        changed = [key for key, value in current.items() if previous.get(key) != value]
        if not previous:
            print(f"{now()}  Ausgangslage nach Poll {polls}:")
            for key, value in current.items():
                print(f"           {key:38s} = {value}")
        elif changed:
            print(f"{now()}  Poll {polls}, geaendert:")
            for key in changed:
                print(f"           {key:38s} {previous.get(key)} -> {current[key]}")

        # The verdict line. If the reported photo is always the newest one
        # delivered to the frame, the field carries no news about the glass.
        reported = current.get("last_impression.asset_id")
        newest = current.get("last_feed_item.assets.0.id")
        if not previous or changed:
            verdict = "GLEICH dem neuesten Foto" if reported == newest else "ABWEICHEND"
            print(
                f"           -> gemeldet {short(reported)}, neuestes "
                f"{short(newest)}: {verdict}"
            )

        asset_changed = not previous or "last_impression.asset_id" in changed
        if folder is not None and asset_changed:
            name = await save_thumbnail(
                client._session,  # noqa: SLF001
                dig(frame, "last_impression.asset"),
                folder,
                f"{saved:02d}-{datetime.now().strftime('%H%M%S')}",
            )
            if name:
                saved += 1
                print(f"           Vorschau gespeichert: {name}")

        previous = current
        await asyncio.sleep(interval)

    print(f"\n{now()}  Ende nach {polls} Abrufen, {saved} Vorschaubildern.")


async def main() -> int:
    """Run the phases the command line asks for."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame-id", help="Rahmen-ID; sonst der erste Rahmen")
    parser.add_argument(
        "--device-id",
        default="probe-now-playing",
        help="X-Client-Device-Id fuer diese Sitzung",
    )
    parser.add_argument("--watch-minutes", type=int, default=0)
    parser.add_argument("--watch-interval", type=int, default=20)
    parser.add_argument("--skip-endpoints", action="store_true")
    parser.add_argument("--skip-includes", action="store_true")
    parser.add_argument(
        "--triggers",
        action="store_true",
        help="Phase 0: welcher Abruf laesst den Rahmen melden",
    )
    parser.add_argument(
        "--thumbnails",
        help="Ordner fuer die Vorschaubilder der gemeldeten Fotos",
    )
    args = parser.parse_args()

    email = os.environ.get("AURA_EMAIL")
    password = os.environ.get("AURA_PASSWORD")
    if not email or not password:
        print("AURA_EMAIL und AURA_PASSWORD muessen gesetzt sein.", file=sys.stderr)
        return 2

    async with aiohttp.ClientSession() as session:
        client = AuraClient(session, args.device_id, email=email, password=password)
        try:
            await client.login(email, password)
        except FAILURES as err:
            print(f"Anmeldung schlug fehl: {err}", file=sys.stderr)
            return 1

        frame_id = args.frame_id
        if not frame_id:
            frames = await client.get_frames()
            if not frames:
                print("Keine Rahmen am Konto.", file=sys.stderr)
                return 1
            frame_id = str(frames[0].get("id"))
            print(f"Rahmen: {frame_id}")

        if args.triggers:
            await probe_triggers(client, frame_id)
        if not args.skip_endpoints:
            await probe_endpoints(client, frame_id)
        if not args.skip_includes:
            await probe_includes(client, frame_id)
        if args.watch_minutes:
            await watch(
                client,
                frame_id,
                args.watch_minutes,
                args.watch_interval,
                Path(args.thumbnails) if args.thumbnails else None,
            )

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\nAbgebrochen.")

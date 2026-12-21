#!/usr/bin/env python3
"""Find out whether the frame takes any slideshow interval, or only the app's.

The slideshow interval entity sends whole minutes, as seconds, in
``slideshow_interval`` -- the field the Aura app writes. The frame has only
ever been seen with values the app wrote, so whether it keeps an odd number
as it is, rounds it to one of the app's steps or refuses it is a measurement,
not something the API says.

This WRITES the one field, then reads the frame back twice: straight away,
which is what the cloud stored, and after --wait seconds, by which time the
frame has had a chance to answer. ``slideshow_auto`` is printed alongside,
since it sits next to the interval and may be what overrides it.

The value is left in place, so the frame can be watched against it: with a
seven-minute interval, the photo should move on every seven minutes, and the
Aura app should show seven minutes (or say what it made of them). The line
at the end puts the old value back.

Credentials come from the environment and are never printed:

    export AURA_EMAIL='du@example.com'
    export AURA_PASSWORD='...'          # ein fuehrendes Leerzeichen haelt es
                                        # aus der Shell-History heraus
    .venv/bin/python scripts/probe_slideshow_interval.py --minutes 7
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.aura_frames.api import (  # noqa: E402
    AuraApiError,
    AuraAuthError,
    AuraClient,
)

FIELDS = ("slideshow_interval", "slideshow_auto")


def line(label: str, frame: dict[str, Any]) -> str:
    """Return the two slideshow fields of a frame record, on one line."""
    values = "  ".join(f"{name}={frame.get(name)!r}" for name in FIELDS)
    return f"  {label:<22} {values}"


async def probe(
    frame_id: str | None, device_id: str, seconds: int, wait: float
) -> int:
    """Write the interval, read it back, and report."""
    email = os.environ.get("AURA_EMAIL")
    password = os.environ.get("AURA_PASSWORD")
    if not email or not password:
        print("AURA_EMAIL und AURA_PASSWORD setzen.", file=sys.stderr)
        return 2

    async with aiohttp.ClientSession() as session:
        client = AuraClient(session, device_id)
        try:
            await client.login(email, password)
            if not frame_id:
                frames = await client.get_frames()
                if not frames:
                    print("Dieses Konto hat keinen Rahmen.", file=sys.stderr)
                    return 1
                frame_id = str(frames[0].get("id"))

            async def read() -> dict[str, Any]:
                return await client.get_frame(
                    frame_id, include_recent_assets=False, ensure_schedule=False
                )

            before = await read()
            print(f"Rahmen {frame_id} ({before.get('name')!r})")
            print(line("vorher", before))

            answer = await client.update_frame(
                frame_id, {"slideshow_interval": seconds}
            )
            answered = answer.get("frame", answer) if isinstance(answer, dict) else {}
            print(f"  geschrieben            slideshow_interval={seconds!r}")
            print(line("Antwort auf PUT", answered if isinstance(answered, dict) else {}))
            print(line("sofort gelesen", await read()))

            print(f"  ... {wait:g} s warten ...")
            await asyncio.sleep(wait)
            after = await read()
            print(line(f"nach {wait:g} s", after))
        except AuraAuthError as err:
            print(f"Anmeldung fehlgeschlagen: {err}", file=sys.stderr)
            return 1
        except AuraApiError as err:
            print(f"API-Fehler: {err}", file=sys.stderr)
            return 1

    stored = after.get("slideshow_interval")
    print()
    if stored == seconds:
        print(f"Der Wert steht unverändert: {seconds} s.")
    else:
        print(f"Gesendet {seconds} s, gespeichert {stored!r}.")
    print(
        "Jetzt am Rahmen und in der App nachsehen, ob der Takt stimmt. Zurück:"
    )
    old = before.get("slideshow_interval")
    if isinstance(old, int) and not isinstance(old, bool) and old > 0:
        print(
            "  .venv/bin/python scripts/probe_slideshow_interval.py "
            f"--frame-id {frame_id} --seconds {old}"
        )
    else:
        print(f"  (vorher stand {old!r} -- in der App zurückstellen)")
    return 0


def main() -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--frame-id", help="sonst wird der erste Rahmen genommen")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--minutes", type=float, help="zu schreibendes Intervall")
    which.add_argument("--seconds", type=int, help="dasselbe in Sekunden")
    parser.add_argument(
        "--wait",
        type=float,
        default=30.0,
        help="Sekunden bis zum zweiten Lesen (Standard 30)",
    )
    parser.add_argument(
        "--device-id",
        default="AURA-PROBE-0000-0000-000000000000",
        help="Geraetekennung fuer die Anmeldung",
    )
    args = parser.parse_args()
    seconds = args.seconds if args.seconds is not None else round(args.minutes * 60)
    if seconds <= 0:
        parser.error("das Intervall muss positiv sein")
    return asyncio.run(probe(args.frame_id, args.device_id, seconds, args.wait))


if __name__ == "__main__":
    sys.exit(main())

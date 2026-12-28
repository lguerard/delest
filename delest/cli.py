"""Main loop and command line."""

import sys
import time
from pathlib import Path

from . import common, state
from .common import CONFIG_DIR, log
from .engine import slim_settings_load, slim_start
from .importer import (
    LEGACY_DIR, migrate_legacy, SLIM_QUEUE_IMPORT, slim_queue_imports,
)
from .hooks import HOOK_PORT, hook_start
from .state import slim_gains_init
from .web import slim_ui_start


LOOP_SECONDS = 30


def main() -> None:
    """Vérifier, importer, servir la page, pour toujours."""
    copied = migrate_legacy(Path(LEGACY_DIR) if LEGACY_DIR else None, CONFIG_DIR)
    if copied:
        log(f"delest: state taken over from {LEGACY_DIR}: {', '.join(copied)}")
    slim_settings_load()
    slim_gains_init()
    apps = ", ".join(t[0] for t in (common.RADARR, common.SONARR) if t[1] and t[2]) or "none"
    log(f"delest: {'on' if state.SLIM_ENABLED else 'off (DELEST_ENABLED=false): page only'}, "
        f"{apps}, one title every {state.SLIM_INTERVAL / 60:g} min, at most {state.SLIM_RATIO:.0%} "
        f"of the size, imports: {'hook' if HOOK_PORT > 0 else 'no hook'}"
        f"{', *arr queue' if SLIM_QUEUE_IMPORT else ''}")
    slim_ui_start()
    hook_start()
    while True:
        slim_start()
        try:
            slim_queue_imports()
        except Exception as exc:  # jamais bloquant : au prochain tour
            log(f"slim: queue check failed: {exc}")
        time.sleep(LOOP_SECONDS)


def run() -> None:
    """Command line: ``python -m delest [--selftest]``."""
    if "--selftest" in sys.argv:
        tests.selftest()
    else:
        main()


# Imported last: these modules import this one.
from . import tests  # noqa: E402

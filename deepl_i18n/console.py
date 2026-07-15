"""Duenne Ausgabe-Schicht: nutzt `rich` (optionales Extra) fuer huebsche Terminal-Ausgabe,
faellt sonst auf einfaches print() zurueck.

rich wird NUR verwendet, wenn es installiert ist UND die Ausgabe ein echtes Terminal ist
UND NO_COLOR nicht gesetzt ist — bei Pipes/Redirects/Tests bleibt alles unveraendert Plain.
"""

import contextlib
import os
import sys


def _rich_available():
    try:
        import rich  # noqa: F401

        return True
    except ImportError:
        return False


USE_RICH = _rich_available() and sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

_STYLE = {
    "success": "green",
    "warn": "yellow",
    "error": "bold red",
    "muted": "dim",
    "head": "bold",
}

_console = None


def _con():
    global _console
    if _console is None:
        from rich.console import Console

        _console = Console()
    return _console


def msg(text="", kind=None):
    """Eine Zeile ausgeben — mit Farbe (rich) oder plain."""
    if USE_RICH and kind:
        _con().print(text, style=_STYLE.get(kind), highlight=False)
    else:
        print(text)


def print_table(columns, rows, title=None):
    """Tabelle als rich.Table oder plain ausgerichtet."""
    if USE_RICH:
        from rich.table import Table

        table = Table(title=title, title_style="bold")
        for col in columns:
            table.add_column(str(col))
        for row in rows:
            table.add_row(*[str(x) for x in row])
        _con().print(table)
        return
    if title:
        print(title)
    cols = [str(c) for c in columns]
    widths = [len(cols[i]) for i in range(len(cols))]
    for row in rows:
        for i in range(len(cols)):
            widths[i] = max(widths[i], len(str(row[i])))
    print("  ".join(cols[i].ljust(widths[i]) for i in range(len(cols))))
    for row in rows:
        print("  ".join(str(row[i]).ljust(widths[i]) for i in range(len(cols))))


# --- Fortschrittsbalken ------------------------------------------------------


class _NoBar:
    def advance(self, n=1):
        pass


class _PlainBar:
    def __init__(self, label, total):
        self.label = label
        self.total = total or 1
        self.done = 0

    def advance(self, n=1):
        self.done += n
        pct = int(self.done / self.total * 100)
        print(f"\r  {self.label}: [{self.done}/{self.total}] {pct}%", end="", flush=True)


class _RichBar:
    def __init__(self, progress, task_id):
        self._p = progress
        self._t = task_id

    def advance(self, n=1):
        self._p.advance(self._t, n)


def _new_rich_progress():
    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        TextColumn,
        TimeRemainingColumn,
    )
    from rich.progress import (
        Progress as RichProgress,
    )

    return RichProgress(
        TextColumn("[bold]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeRemainingColumn(),
    )


class Progress:
    """Fortschritts-Kontext.

    mode 'seq'      : ein kurzlebiger Balken pro Sprache (sequentiell)
    mode 'parallel' : eine gemeinsame Live-Anzeige mit einem Balken je Sprache
    mode 'off'      : keine Balken (z.B. paralleler Plain-Modus — waeren sonst verschraenkt)
    """

    def __init__(self, mode):
        self.mode = mode
        self._shared = None

    def __enter__(self):
        if self.mode == "parallel" and USE_RICH:
            self._shared = _new_rich_progress()
            self._shared.start()
        return self

    def __exit__(self, *exc):
        if self._shared is not None:
            self._shared.stop()

    @contextlib.contextmanager
    def bar(self, label, total):
        if self.mode == "off":
            yield _NoBar()
            return
        if self._shared is not None:  # parallel + rich
            task_id = self._shared.add_task(label, total=total)
            yield _RichBar(self._shared, task_id)
            return
        if self.mode == "seq" and USE_RICH:
            prog = _new_rich_progress()
            prog.start()
            task_id = prog.add_task(label, total=total)
            try:
                yield _RichBar(prog, task_id)
            finally:
                prog.stop()
            return
        # sequentiell, plain
        bar = _PlainBar(label, total)
        try:
            yield bar
        finally:
            print()  # Zeilenumbruch nach dem \r-Balken

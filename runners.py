"""The site's Runners page: start, stop, set up and watch the jobs of ``main.py``.

Each run is the same command somebody would type, as a process of its own, one at a time: every
process has its own rate limiter, so two would hit the same sites twice as fast. What was
changed on the page is kept in ``state.json`` beside the logs, never in the config file.
"""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import namedtuple
from functools import lru_cache
from typing import Callable, Dict, List, Optional
from urllib.parse import urlsplit

from config import BOOK_SOURCES, PEOPLE_SOURCES, Config, load_config, parse_duration

log = logging.getLogger("ortho_scraper.runners")

PORTAL_ENV = "ORTHO_SCRAPER_PORTAL"     # set for our processes: they stop when we are gone
KEEP_RUNS = 50
STOP_AFTER = 10                         # seconds to finish cleanly before a run is killed
LOG_TAIL = 64 * 1024
MAX_SPEED = 10                          # requests per second; these are other people's sites

# ``key`` is a config key, or one of the FLAGS, or "repeat".
Field = namedtuple("Field", "key label kind low high choices group",
                   defaults=(None, None, None, None))
# switch: the config key that lets it run. busy: it writes saints, so nothing else may.
# refresh: the site must read the database again afterwards.
Runner = namedtuple("Runner", "title about switch decisions busy refresh",
                    defaults=(None, False, False, False))

RUNNERS: Dict[str, Runner] = {
    "all": Runner("Run all", "Everything below in order, except Enrich, which Saints includes. Uses "
                  "the settings saved for each; skips what is switched off in the config file.",
                  None, True, True, True),
    "wiki": Runner("Wiki crawl", "Pages, credits and media of the chosen OrthodoxWiki categories."),
    "saints": Runner("Saints", "Names, ids and lives from Wikipedia and Wikidata, then OrthodoxWiki's.",
                     "saints.enabled", True, True, True),
    "enrich": Runner("Enrich", "Only the lives from OrthodoxWiki pages already crawled.",
                     "saints.enabled", True, True, True),
    "life": Runner("Birth and repose", "When and where saints were born and died.",
                   "saints.enabled", True, True, True),
    "calendar": Runner("Calendar", "Feast days and names from orthocal.info.",
                       "orthocal.enabled", True, True, True),
    "oca": Runner("OCA calendar", "Feast days from oca.org, some pages a run until the year is read.",
                  "oca.enabled", True, True, True),
    "dedupe": Runner("Dedupe", "Joins different names of one saint.", None, True, True, True),
    "people": Runner("People and ties", "Teachers, writers, offices and who taught whom, from patristic.io, OrthodoxWiki and "
                     "Wikidata.", "people.enabled", True, False, True),
    "books": Runner("Books", "What they wrote and its subjects, from Wikidata, OrthodoxWiki, the Library of Congress "
                    "(3 seconds a request) and Open Library's files, if you downloaded them.", "books.enabled", True, False, True),
    "icons": Runner("Icons", "Icon images whose license allows it.",
                    "icons.enabled", False, False, True),
    "notify": Runner("Notifications", "Today's feast and new-icon notices for followers."),
    "stats": Runner("Coverage report", "Counts of saints, icons and claims, and how many of our questions the books answer. "
                    "Changes nothing.", None, True),
    "review": Runner("Review worklist", "What automation couldn't resolve. Changes nothing.",
                     None, True),
}
REPORTS = ("stats", "review")
FLAGS = {"force_recrawl": "--force-recrawl", "dry_run": "--dry-run"}
_IN_ALL = ("wiki", "saints", "calendar", "oca", "people", "books", "icons")    # whose settings "all" uses

_SPEED = ("Requests per second", "number", 0.01, MAX_SPEED)
_FIELDS = {
    "wiki": [
        Field("scraper.categories", "Categories", "list", 1),
        Field("scraper.recurse_subcategories", "Include subcategories", "bool"),
        Field("scraper.max_subcategory_depth", "Levels of subcategories", "int", 0, 10),
        Field("scraper.recrawl_after", "Fetch unchanged pages again after (0: never)", "duration", 0),
        Field("scraper.reconcile_deletions", "Look for deleted pages", "bool"),
        Field("scraper.media.enabled", "Download media", "bool"),
        Field("scraper.rate_limit.requests_per_second", *_SPEED)],
    "saints": [
        Field("saints.wikipedia_articles", "Wikipedia lists to read", "list", 1),
        Field("saints.extra_articles", "Articles about saints no list names", "list", 0),
        Field("saints.max_records", "At most this many saints", "int", 1, 100000),
        Field("saints.rate_limit.requests_per_second", *_SPEED)],
    "enrich": [Field("saints.rate_limit.requests_per_second", *_SPEED)],
    "life": [Field("saints.rate_limit.requests_per_second", *_SPEED)],
    "calendar": [
        Field("orthocal.traditions", "Traditions", "choices", 1, choices=("slavic", "greek")),
        Field("orthocal.year", "Year (a leap year)", "int", 1900, 2200),
        Field("orthocal.rate_limit.requests_per_second", *_SPEED)],
    "oca": [Field("oca.pages_per_run", "Pages to read per run (10 seconds each)", "int", 1, 1000)],
    "people": [Field("people.sources", "Sources", "choices", 1, choices=PEOPLE_SOURCES),
               Field("saints.rate_limit.requests_per_second", *_SPEED)],
    "books": [Field("books.sources", "Sources", "choices", 1, choices=BOOK_SOURCES),
              Field("saints.rate_limit.requests_per_second", *_SPEED)],
    "dedupe": [Field("dry_run", "Preview only: list what would be joined", "bool")],
}
_ICON_FIELDS = {
    "queries": ("Search terms", "list", 1),
    "search_terms": ("Search terms", "list", 1),
    "category": ("Category", "text"),
    "subcat_depth": ("Levels of subcategories", "int", 0, 10),
    "max_objects": ("At most this many", "int", 1, 100000),
    "max_files": ("At most this many", "int", 1, 100000),
}
_ICON_SOURCES = {
    "met_api": ("The Met", "queries", "max_objects"),
    "wikimedia": ("Wikimedia Commons", "search_terms", "max_files"),
    "wikipedia": ("Wikipedia", "category", "subcat_depth", "max_files"),
    "wikiart": ("WikiArt", "queries", "max_objects"),
    "openverse": ("Openverse", "queries", "max_objects"),
    "iconsaint": ("ICONSAINT",),
}

_PROGRESS = re.compile(r"(?:\[(?:\w+ )?|\b(?:read|looked up) )(\d+)/(\d+)\b(?:[^\]]*? ETA ([^\]]+))?")
_COUNT = re.compile(r"\[\w+ (\d+)\] ")
_LINE = re.compile(r"^[\d-]+ [\d:,]+ (\w+) +[\w.]+: (.*)")


def fields(runner: str, config: Config) -> List[Field]:
    out = list(_FIELDS.get(runner, ()))
    if runner == "icons":
        out += [Field("icons.rate_limit.requests_per_second",
                      "Requests per second, for sources without a speed of their own", *_SPEED[1:]),
                Field("force_recrawl", "Fetch every image again", "bool")]
        for name in config.icons.sources:
            if name in _ICON_SOURCES:
                title, *own = _ICON_SOURCES[name]
                key = f"icons.sources.{name}."
                out.append(Field(key + "enabled", f"Use {title}", "bool", group=title))
                out += [Field(key + k, *_ICON_FIELDS[k], group=title) for k in own]
    if runner not in REPORTS:
        out.append(Field("repeat", "Repeat this long after it ends (empty: never)", "duration", 60))
    return out


def value_of(config: Config, key: str):
    """What the config says for a key, as the page shows it."""
    if key in FLAGS:
        return False
    if key == "repeat":
        return ""
    value = config
    for part in key.split("."):
        value = value[part] if isinstance(value, dict) else getattr(value, part)
    if hasattr(value, "total_seconds"):
        seconds = value.total_seconds()
        for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
            if seconds and seconds % size == 0:
                return f"{seconds / size:g} {unit}"
        return f"{seconds:g} seconds" if seconds else "0"
    return value


def _clean(f: Field, value):
    """The value as it will be used; raises ValueError, naming the field, if it can't be."""
    def need(ok, what):
        if not ok:
            raise ValueError(f"{f.group + ': ' if f.group else ''}{f.label}: {what}")
    if f.kind == "bool":
        need(isinstance(value, bool), "yes or no")
    elif f.kind in ("int", "number"):
        need(isinstance(value, (int,) if f.kind == "int" else (int, float))
             and not isinstance(value, bool), "a whole number" if f.kind == "int" else "a number")
        need(f.low <= value <= f.high, f"from {f.low} to {f.high}")
    elif f.kind in ("list", "choices"):
        need(isinstance(value, list) and all(isinstance(v, str) for v in value), "a list")
        value = list(dict.fromkeys(v.strip() for v in value if v.strip()))
        need(len(value) >= f.low, "at least one")
        need(f.kind == "list" or set(value) <= set(f.choices), "unknown choice")
    else:
        need(isinstance(value, str), "text")
        value = value.strip()
        if f.kind == "duration" and (value or f.key != "repeat"):
            try:
                seconds = parse_duration(value).total_seconds()
            except (ValueError, OverflowError):
                seconds = None
            need(seconds is not None, 'a time like "6 hours" or "7 days"')
            need(f.low <= seconds <= 10 * 366 * 86400,
                 f"from {f.low} seconds to 10 years" if f.low else "at most 10 years")
        elif f.kind == "text":
            need(value, "needed")
    return value


@lru_cache(maxsize=64)
def _load(path: str, changed: int, overrides: str) -> Config:
    return load_config(path, json.loads(overrides))


def target(runner: str, c: Config) -> str:
    """Where it reads from, with these settings."""
    if runner == "wiki":
        return f"{urlsplit(c.scraper.api_url).hostname} · {', '.join(c.scraper.categories)}"
    if runner == "saints":
        return f"en.wikipedia.org, wikidata.org · {', '.join(c.saints.wikipedia_articles)}"
    if runner == "calendar":
        return f"orthocal.info · {c.orthocal.year} · {', '.join(c.orthocal.traditions)}"
    if runner == "oca":
        return f"oca.org · {c.oca.year} and {c.oca.other_year}"
    if runner == "icons":
        return ", ".join(_ICON_SOURCES.get(s.name, (s.name,))[0]
                         for s in c.icons.enabled_sources()) or "No source is switched on"
    return {"life": "wikidata.org", "people": ", ".join(c.people.sources), "books": ", ".join(c.books.sources),
            "enrich": "Crawled OrthodoxWiki pages, wikidata.org",
            "dedupe": "Saints in the database, Wikipedia redirects",
            "all": "Every source below"}.get(runner, "The database")


class Runs:
    """The queue, the run going on, repeats and history. ``begin`` starts the worker thread."""

    def __init__(self, config_path: str, decisions_path: str, folder: str,
                 program: Optional[List[str]] = None):
        self._config_path = os.path.abspath(config_path)
        self._decisions = decisions_path
        self._folder = folder
        self._program = program or [
            sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")]
        self._cond = threading.Condition(threading.RLock())
        self._queue: List[dict] = []
        self._current: Optional[dict] = None
        self._proc: Optional[subprocess.Popen] = None
        self._waiting: Dict[str, float] = {}        # runner -> when its last run ended
        self._closing = False
        self._thread: Optional[threading.Thread] = None
        os.makedirs(folder, exist_ok=True)
        self._state_path = os.path.join(folder, "state.json")
        self._settings, self._runs = self._read_state()

    # ---- state on disk ----
    def _read_state(self):
        try:
            with open(self._state_path, encoding="utf-8") as fh:
                state = json.load(fh)
            settings, runs = dict(state["settings"]), list(state["runs"])
        except FileNotFoundError:
            return {}, []
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("%s can't be read (%s); kept as .bad, starting anew.", self._state_path, exc)
            os.replace(self._state_path, self._state_path + ".bad")
            return {}, []
        for run in runs:
            if run["ended"] is None:
                run.update(status="stopped", ended=run["started"], note="The site closed during it.")
        return settings, runs

    def _write_state(self) -> None:
        for old in self._runs[:-KEEP_RUNS]:
            try:
                os.remove(self._log_path(old))
            except FileNotFoundError:
                pass
        del self._runs[:-KEEP_RUNS]
        with open(self._state_path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"settings": self._settings, "runs": self._runs}, fh, ensure_ascii=False)
        os.replace(self._state_path + ".tmp", self._state_path)

    def _log_path(self, run: dict) -> str:
        return os.path.join(self._folder, run["id"] + ".log")

    # ---- settings ----
    def _load(self, settings: Optional[dict] = None) -> Config:
        overrides = {k: v for k, v in (settings or {}).items() if k not in FLAGS and k != "repeat"}
        try:
            return _load(self._config_path, os.stat(self._config_path).st_mtime_ns,
                         json.dumps(overrides, sort_keys=True))
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001 - the parser has errors of its own
            raise ValueError(f"The config file can't be read: {exc}") from exc

    def _own(self, runner: str) -> dict:
        """The settings saved for a runner that it still has."""
        keys = {f.key for f in fields(runner, self._load())}
        return {k: v for k, v in self._settings.get(runner, {}).items() if k in keys}

    def _effective(self, runner: str) -> dict:
        if runner != "all":
            return self._own(runner)
        merged = {}
        for name in _IN_ALL:
            merged.update(self._own(name))
        merged.pop("repeat", None)
        return {**merged, **self._own("all")}

    def configure(self, runner: str, values: dict) -> None:
        """Save what differs from the config file, so that later edits there still count."""
        base = self._load()
        known = {f.key: f for f in fields(self._known(runner), base)}
        if not isinstance(values, dict) or not set(values) <= set(known):
            raise ValueError("unknown setting")
        # What is as in the file stays unchecked: a source switched off may lack its terms.
        values = {k: _clean(known[k], v) for k, v in values.items() if v != value_of(base, k)}
        changed = self._load(values)                    # refuses what the config would
        with self._cond:
            self._settings[runner] = {
                k: v for k, v in values.items()
                if (v if k in FLAGS or k == "repeat" else value_of(changed, k)) != value_of(base, k)}
            self._write_state()
            self._cond.notify_all()                     # the repeat may have changed

    @staticmethod
    def _known(runner) -> str:
        if not isinstance(runner, str) or runner not in RUNNERS:
            raise ValueError("There is no such runner.")
        return runner

    def command(self, runner: str) -> List[str]:
        spec, settings = RUNNERS[runner], self._effective(runner)
        self._load(settings)
        out = [*self._program, runner, "--config", self._config_path]
        if spec.decisions:
            out += ["--curation", self._decisions]
        if spec.switch:             # pressing Start is what switches it on
            settings = {**settings, spec.switch: True}
        for key, value in settings.items():
            if key in FLAGS:
                out += [FLAGS[key]] * bool(value)
            elif key != "repeat":
                out += ["--set", f"{key}={json.dumps(value, ensure_ascii=False)}"]
        return out

    # ---- what the page asks for ----
    def start(self, runner: str) -> None:
        self._known(runner)
        with self._cond:
            if self._closing:
                raise ValueError("The site is closing.")
            if any(r["runner"] == runner for r in [*self._queue, self._current or {"runner": None}]):
                raise ValueError("It is already running or queued.")
            self._enqueue(runner)

    def _enqueue(self, runner: str) -> None:
        self.command(runner)                            # refuse now, not when its turn comes
        self._waiting.pop(runner, None)
        self._queue.append({"runner": runner})
        self._cond.notify_all()

    def stop(self, runner: str) -> None:
        """End its run, or take it out of the queue; either way it won't repeat."""
        self._known(runner)
        with self._cond:
            self._waiting.pop(runner, None)
            self._queue = [r for r in self._queue if r["runner"] != runner]
            if self._current and self._current["runner"] == runner:
                self._interrupt()

    def _interrupt(self) -> None:
        self._current["stopping"] = True
        proc = self._proc
        if proc and proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            timer = threading.Timer(STOP_AFTER, lambda: proc.poll() is None and proc.kill())
            timer.daemon = True
            timer.start()

    def _due(self, runner: str) -> Optional[float]:
        repeat = self._settings.get(runner, {}).get("repeat")
        return self._waiting[runner] + parse_duration(repeat).total_seconds() if repeat else None

    def view(self) -> dict:
        with self._cond:
            base, cards = self._load(), []
            for name, spec in RUNNERS.items():
                own, card = self._own(name), {"id": name, "title": spec.title, "about": spec.about}
                try:
                    card["target"] = target(name, self._load(self._effective(name)))
                except ValueError as exc:
                    card["target"], card["problem"] = "", str(exc)
                card["fields"] = [
                    {**f._asdict(), "default": value_of(base, f.key),
                     "value": own.get(f.key, value_of(base, f.key)), "changed": f.key in own}
                    for f in fields(name, base)]
                due = self._due(name) if name in self._waiting else None
                card["state"] = (
                    "stopping" if self._current and self._current["runner"] == name
                    and self._current.get("stopping") else
                    "running" if self._current and self._current["runner"] == name else
                    "queued" if any(r["runner"] == name for r in self._queue) else
                    "waiting" if due else "idle")
                card["due"] = due
                card["last"] = next((r for r in reversed(self._runs) if r["runner"] == name), None)
                cards.append(card)
            # Copied through JSON: the worker goes on changing the run while this is sent.
            return json.loads(json.dumps(
                {"now": time.time(), "runners": cards, "runs": self._runs[::-1]}))

    def log_tail(self, run_id: str) -> Optional[str]:
        with self._cond:
            run = next((r for r in self._runs if r["id"] == run_id), None)
        if not run or not os.path.exists(self._log_path(run)):
            return None
        with open(self._log_path(run), "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - LOG_TAIL))
            text = fh.read().decode("utf-8", "replace")
        return text if size <= LOG_TAIL else "…\n" + text.partition("\n")[2]

    # ---- the worker ----
    def begin(self, busy: threading.Lock, refresh: Callable[[], None]) -> None:
        """``busy`` is held while a run or the site changes saints; ``refresh`` makes the site
        read the database again."""
        self._thread = threading.Thread(target=self._work, args=(busy, refresh), daemon=True)
        self._thread.start()

    def close(self) -> None:
        with self._cond:
            self._closing = True
            self._queue.clear()
            if self._current:
                self._interrupt()
            self._cond.notify_all()
        if self._thread:
            self._thread.join(STOP_AFTER + 5)

    def _next(self) -> Optional[dict]:
        """Wait for the next run; None when closing."""
        with self._cond:
            while not self._closing:
                due = {r: self._due(r) for r in self._waiting}
                for runner, at in due.items():
                    if at is None:
                        del self._waiting[runner]       # its repeat was taken away
                    elif at <= time.time():
                        try:
                            self._enqueue(runner)
                        except ValueError as exc:
                            log.warning("%s isn't repeated: %s", runner, exc)
                            self._waiting.pop(runner, None)
                if self._queue:
                    self._current = self._queue.pop(0)
                    return self._current
                soon = [at for at in due.values() if at]
                # At most a minute, so a computer that slept doesn't oversleep.
                self._cond.wait(min(60, max(.05, min(soon) - time.time())) if soon else None)
            return None

    def _work(self, busy: threading.Lock, refresh: Callable[[], None]) -> None:
        while self._next():
            run = self._current
            spec = RUNNERS[run["runner"]]
            held = False
            try:
                while spec.busy and not held and not run.get("stopping"):
                    held = busy.acquire(timeout=.2)
                if not run.get("stopping"):
                    self._run(run)
                    if spec.refresh and not run["settings"].get("dry_run") and not self._closing:
                        held = held or busy.acquire()
                        self._refresh(run, refresh)
            except Exception as exc:  # noqa: BLE001 - one bad run must not end the worker
                log.exception("Running %s failed", run["runner"])
                run.update(status="failed", note=str(exc))
            finally:
                if held:
                    busy.release()
                self._finish(run)

    def _finish(self, run: dict) -> None:
        with self._cond:
            if "id" in run and run["ended"] is None:
                run["ended"] = time.time()
            stopped = run.pop("stopping", False)
            if self._settings.get(run["runner"], {}).get("repeat") and not stopped:
                self._waiting[run["runner"]] = time.time()
            self._current = self._proc = None
            self._write_state()

    @staticmethod
    def _refresh(run: dict, refresh: Callable[[], None]) -> None:
        run["line"] = "Reading the database again for this site…"
        try:
            refresh()
        except Exception as exc:  # noqa: BLE001 - the run itself is done
            log.exception("Reading the database again failed")
            run["note"] = f"The site still shows what was there before: {exc}"

    def _run(self, run: dict) -> None:
        with self._cond:
            run.update(id=str(time.time_ns()), started=time.time(), ended=None, status="running",
                       settings=self._effective(run["runner"]), done=None, total=None, eta=None,
                       line="Starting…", warnings=0, note=None)
            self._runs.append(run)
            self._write_state()
            command = self.command(run["runner"])
            # Its own session, so that Ctrl-C reaches it once: from us.
            self._proc = proc = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                start_new_session=True, encoding="utf-8", errors="replace",
                env={**os.environ, PORTAL_ENV: "1", "PYTHONUNBUFFERED": "1",
                     "PYTHONIOENCODING": "utf-8"})
            if run.get("stopping"):
                self._interrupt()
        with open(self._log_path(run), "w", encoding="utf-8") as out:
            for line in proc.stdout:
                out.write(line)
                out.flush()
                with self._cond:
                    read_line(run, line)
        code = proc.wait()
        proc.stdin.close()
        proc.stdout.close()
        with self._cond:
            run["ended"] = time.time()
            run["status"] = "stopped" if run.get("stopping") else "failed" if code else "finished"
            if run["status"] == "failed":
                run["note"] = f"Ended with code {code}. The log says why."


def read_line(run: dict, line: str) -> None:
    """Take progress and warnings from a line of the log."""
    found = _LINE.match(line)
    if not found:
        return
    level, text = found.groups()
    run["warnings"] += level in ("WARNING", "ERROR", "CRITICAL")
    if text.strip("= "):
        run["line"] = text.strip()[:300]
    progress, count = _PROGRESS.search(text), _COUNT.search(text)
    if progress:
        run.update(done=int(progress[1]), total=int(progress[2]), eta=progress[3])
    elif count:
        run.update(done=int(count[1]), total=None, eta=None)

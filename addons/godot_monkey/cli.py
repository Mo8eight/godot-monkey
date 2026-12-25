"""godot-monkey: send random input to a Godot 4 project and report what breaks."""
import argparse
import errno
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

__version__ = "0.1.0"

AUTOLOAD_DIR = "_godot_monkey"
MAC_APP = "/Applications/Godot.app/Contents/MacOS/Godot"

ERROR_RE = re.compile(
    r"^(SCRIPT ERROR|USER SCRIPT ERROR|ERROR|USER ERROR|SHADER ERROR|Parse Error|FATAL)\b[: ]"
)
LOAD_FAIL_RE = re.compile(r"Failed to load script|Parse Error|Cannot load|Failed loading resource")
# A game that prints without a line end (printraw) leaves its text in front of the next line.
GLUED_RE = re.compile(r"MONKEY_(USERDIR|START|BEAT|INPUT|END) ")
# The same words can be the game's own text, so an error only counts once Godot's "at:" line follows it.
GLUED_ERROR_RE = re.compile(r"(USER )?(SCRIPT|SHADER) ERROR: ")
OTHER_HEAD_RE = re.compile(r"WARNING: |(?<!SCRIPT )(?<!SHADER )ERROR: ")
AT_RE = re.compile(r"( +)at: ")
CRASH_RE = re.compile(r"handle_crash|Program crashed|CrashHandlerException")
# The one line Godot's own crash handler starts with, never behind other text. The numbered lines after it are the stack.
DEATH_RE = re.compile(r"^(handle_crash|CrashHandlerException): Program crashed")
FRAME_RE = re.compile(r"\s*\[\d+\] ")


def named_godot(explicit=None):
    """The Godot the user named, as (where, path), or None. --godot wins over GODOT."""
    if explicit is not None:
        return "--godot", explicit
    if os.environ.get("GODOT"):
        return "GODOT", os.environ["GODOT"]
    return None


def usable(path):
    """Return an absolute path to run, or None. Takes a file, a macOS .app or a name on PATH."""
    path = os.path.expanduser(path)
    if path.rstrip("/").endswith(".app") and os.path.isdir(path):
        path = os.path.join(path, "Contents", "MacOS", "Godot")
    if not (os.path.isfile(path) and os.access(path, os.X_OK)):
        path = shutil.which(path)
    # absolute, because Godot is started from inside the temporary copy
    return os.path.abspath(path) if path else None


def find_godot(explicit=None):
    """Return a Godot executable path, or None. Order: --godot, GODOT, PATH, macOS app.

    A Godot the user named is used or refused, never replaced by another one."""
    named = named_godot(explicit)
    if named:
        return usable(named[1])
    for name in ("godot", "godot4", "Godot", MAC_APP):  # which(), so a file in this folder is not picked
        found = shutil.which(name)
        if found:
            return os.path.abspath(found)
    return None


def no_godot_message(explicit=None):
    """Say why find_godot() returned None and what to do."""
    named = named_godot(explicit)
    if not named:
        return ("Godot not found. Looked for godot on PATH and for /Applications/Godot.app. "
                "If you have Godot 4, add --godot /path/to/godot. If not, get it from https://godotengine.org")
    path = os.path.expanduser(named[1])
    why = ("it is empty" if not path else "it is a folder, not the program" if os.path.isdir(path)
           else "that file is not executable" if os.path.exists(path) else "no such file or command")
    return 'cannot use %s "%s": %s. No other Godot was tried' % (named + (why,))


def check_godot(godot):
    """Ask Godot for its version. Return (version, None) or (None, why it cannot be used)."""
    try:
        proc = launch([godot, "--version"], None, stdin=subprocess.DEVNULL)
    except OSError as e:
        return None, "could not start %s: %s" % (godot, e.strerror)
    try:
        out = proc.communicate(timeout=60)[0]
    except subprocess.TimeoutExpired:
        return "unknown", None  # a slow first start is no reason to refuse
    finally:  # the whole group: "godot" can be a script that starts the real one
        if proc.poll() is None:
            kill_group(proc)
            proc.wait()
        proc.stdout.close()
    lines = [x.strip() for x in out.splitlines() if x.strip()]
    versions = [x for x in lines if re.match(r"\d+\.\d+\S*$", x)]
    if not versions:
        return None, "%s does not look like Godot. Asked for --version, it printed: %s" % (
            godot, lines[-1][:200] if lines else "nothing")
    if int(versions[-1].split(".")[0]) < 4:
        return None, "%s is Godot %s. godot-monkey needs Godot 4" % (godot, versions[-1])
    return versions[-1], None


def project_problem(project):
    """Say why this is not a Godot 4 project folder, or None."""
    if project.is_file():
        return "%s is a file. Give the folder that holds project.godot%s" % (
            project, ": %s" % project.parent if project.name == "project.godot" else "")
    if not project.is_dir():
        return "no such folder: %s (looked from %s)" % (project, os.getcwd())
    pg = project / "project.godot"
    if not pg.is_file():
        below = sorted(project.glob("*/project.godot"))
        return "no project.godot in %s. %s" % (
            project, "Did you mean %s ?" % below[0].parent if below else "Give the folder that holds it")
    try:
        text = pg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None  # the copy will say why it cannot be read
    m = re.search(r"^\s*config_version\s*=\s*(\d+)", text, re.M)
    if m and int(m.group(1)) < 5:  # 5 is Godot 4
        return ("%s is a project for Godot 3 or older (config_version=%s). godot-monkey needs a Godot 4 project. "
                "Convert a copy of it with Godot 4 first" % (project, m.group(1)))
    if "\ufffd" in text:
        return None  # not UTF-8: the copy will say so
    if not re.search(r'^\s*"?(application/)?run/main_scene(\.\w+)?"?\s*=\s*"[^"]', text, re.M):
        return ("%s has no main scene, so there is no game to start. "
                "Set one in Godot: Project > Project Settings > Application > Run" % project)
    return None


def patch_project_godot(text):
    """Return project.godot text with the monkey autoload first in [autoload]."""
    entry = 'GodotMonkey="*res://%s/monkey.gd"' % AUTOLOAD_DIR
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "[autoload]":
            lines.insert(i + 1, entry)
            return "\n".join(lines) + "\n"
    return text.rstrip("\n") + "\n\n[autoload]\n\n" + entry + "\n"


# This tool can sit in the project as an editor addon. The game must not notice it.
OWN_PLUGIN = re.compile(r'(,\s*)?"res://addons/godot_monkey/plugin\.cfg"(?(1)|(,\s*)?)')


def remove_own_addon(text, dest):
    """Delete the addon from the copy. Return project.godot text that no longer enables it."""
    shutil.rmtree(Path(dest) / "addons" / "godot_monkey", ignore_errors=True)
    return OWN_PLUGIN.sub("", text)


USER_DIR_PREFIX = "godot-monkey-"


# project_settings_override names a second settings file that could move user:// back.
# disable_stdout and disable_stderr would hide every error from us, and the run would look clean.
USER_DIR_KEYS = re.compile(
    r'\s*"?(application/)?(config/(use_custom_user_dir|custom_user_dir_name|project_settings_override)'
    r'|run/disable_std(out|err))\b')


def isolate_user_dir(text, name):
    """Point user:// at a throwaway folder, so random play cannot touch real saves."""
    lines = [x for x in text.splitlines() if not USER_DIR_KEYS.match(x)]
    entry = ["config/use_custom_user_dir=true", 'config/custom_user_dir_name="%s"' % name]
    for i, line in enumerate(lines):
        if line.strip() == "[application]":
            lines[i + 1:i + 1] = entry
            return "\n".join(lines) + "\n"
    return "\n".join(lines).rstrip("\n") + "\n\n[application]\n\n" + "\n".join(entry) + "\n"


def data_dir():
    """The folder in which Godot creates custom user:// folders."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    xdg = os.environ.get("XDG_DATA_HOME", "")
    return Path(xdg) if os.path.isabs(xdg) else Path.home() / ".local" / "share"


def delete_tree(path):
    """Delete a folder. Return True if it is gone.

    Windows refuses to delete a file that is still open, and a killed game can need a moment to let go."""
    for _ in range(10):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return True
        time.sleep(0.3)
    return False


def remove_user_dir(name, lines):
    """Delete this run's throwaway save folder: the expected one and the one Godot reported.

    Only a folder with exactly this run's random name is touched. Returns what is left."""
    paths = {data_dir() / name}
    for _t, text in lines:
        if text.startswith("MONKEY_USERDIR "):
            paths.add(Path(text[len("MONKEY_USERDIR "):]))
    paths = [p for p in paths if p.name == name]
    return [p for p in paths if not delete_tree(p)]


def copy_dir(src, dest, above):
    """Copy a folder as plain files. Links are followed, so the copy cannot write through them.

    `above` holds the real paths of the folders we are inside, so a link back up is skipped.
    File modes and locks are not copied: they would stop the copy from being deleted."""
    above = above | {os.path.realpath(src)}
    os.mkdir(dest)
    for e in sorted(os.scandir(src), key=lambda e: e.name):
        target = os.path.join(dest, e.name)
        if e.name in (".git", "monkey-report"):
            continue
        if os.path.isdir(e.path):
            if os.path.realpath(e.path) not in above:
                copy_dir(e.path, target, above)
        elif os.path.isfile(e.path):  # not dead links, pipes or sockets
            shutil.copyfile(e.path, target)
            if os.access(e.path, os.X_OK):
                os.chmod(target, 0o755)


def make_copy(project, workdir, seed, args):
    dest = Path(workdir) / "project"
    top = Path(project).resolve()
    copy_dir(str(top), str(dest), {str(p) for p in top.parents} | {os.path.realpath(workdir)})
    pg = dest / "project.godot"
    text = isolate_user_dir(pg.read_text(encoding="utf-8"), Path(workdir).name)
    text = remove_own_addon(text, dest)
    pg.write_text(patch_project_godot(text), encoding="utf-8")
    (dest / "override.cfg").unlink(missing_ok=True)
    # Godot reads this one first and then ignores project.godot, with our save folder and our script in it.
    (dest / "project.binary").unlink(missing_ok=True)
    inj = dest / AUTOLOAD_DIR
    inj.mkdir(exist_ok=True)
    shutil.copy(Path(__file__).with_name("monkey.gd"), inj / "monkey.gd")
    cfg = {
        "seed": seed,
        "seconds": args.seconds,
        "interval_ms": args.interval,
        "start_delay_ms": 500,
        "max_steps": args.steps,
        "user_dir": Path(workdir).name,
    }
    (inj / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return dest


class Run:
    """Runs Godot, keeps every output line with the time it arrived."""

    def __init__(self):
        self.lines = []  # (seconds since launch, text)
        self.lock = threading.Lock()
        self.t0 = time.monotonic()
        self.last_beat = None
        self.started = False
        self.ended = False
        self.outlived = False  # a program the game started still holds its output
        self.maybe = None  # (index in lines, column, other) of an error that may be glued to a game's text
        self.other = False  # a warning or engine error is still waiting for its "at:" line

    def split_error(self, text):
        """Cut a real error off the game's text in front of it. Called with every new line, before it is kept."""
        at = AT_RE.match(text)
        if at and self.maybe:
            i, col, other = self.maybe
            # Godot indents "at:" by 10 for these errors, by 5 for a warning and by 3 for an engine error.
            # Into a pipe on Windows it is always 3: then a warning or engine error owns the line.
            if len(at.group(1)) == 10 or len(at.group(1)) == 3 and not other:
                t, line = self.lines[i]
                self.lines[i:i + 1] = [(t, line[:col]), (t, line[col:])]
        if at or text.startswith("MONKEY_"):
            self.maybe, self.other = None, False
        elif ERROR_RE.match(text):
            self.maybe, self.other = None, True
        else:  # a message may take several lines, so remember what was seen until the "at:" line
            errors = list(GLUED_ERROR_RE.finditer(text))
            head = bool(OTHER_HEAD_RE.search(text))
            self.other = self.other or head
            if errors:
                self.maybe = len(self.lines), errors[-1].start(), self.other
            elif head:
                self.maybe = None

    def feed(self, stream):
        for raw in iter(stream.readline, ""):
            text = raw.rstrip("\n")
            now = time.monotonic()
            glued = None if text.startswith("MONKEY_") else GLUED_RE.search(text)
            with self.lock:
                if glued and glued.start():
                    self.lines.append((now - self.t0, text[:glued.start()]))
                    text = text[glued.start():]
                self.split_error(text)
                self.lines.append((now - self.t0, text))
                if text.startswith("MONKEY_START"):
                    self.started = True
                    self.last_beat = now
                elif text.startswith("MONKEY_BEAT") or text.startswith("MONKEY_INPUT"):
                    self.last_beat = now
                elif text.startswith("MONKEY_END"):
                    self.ended = True


def kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    except AttributeError:  # Windows: kill() would leave the programs under this one running
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([taskkill, "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            proc.kill()


def launch(cmd, cwd, stdout=subprocess.PIPE, stdin=None):
    kwargs = {"stdin": stdin, "stdout": stdout, "stderr": subprocess.STDOUT, "encoding": "utf-8",
              "errors": "replace", "cwd": cwd, "bufsize": 1}
    if hasattr(os, "setsid"):
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def run_godot(godot, proj, args, run):
    """Start the game, watch it, fill `run`, return (returncode, reason_killed)."""
    cmd = [godot]
    if not args.window:
        cmd.append("--headless")
    cmd += ["--path", str(proj)]
    run.t0 = time.monotonic()
    proc = launch(cmd, str(proj))
    try:
        t = threading.Thread(target=run.feed, args=(proc.stdout,), daemon=True)
        t.start()
        killed = watch(proc, run, args)
    finally:  # also on Ctrl-C: the game has its own session and would play on
        if proc.poll() is None:
            kill_group(proc)
            proc.wait()
    t.join(timeout=3)
    run.outlived = t.is_alive()
    if not run.outlived:  # closing while the thread still reads would block
        proc.stdout.close()
    return proc.returncode, killed


def watch(proc, run, args):
    """Wait for the game to end. Return None, or why it has to be stopped."""
    hard_limit = args.startup + args.seconds + args.hang + 10
    while proc.poll() is None:
        time.sleep(0.2)
        now = time.monotonic()
        with run.lock:
            started, last, ended = run.started, run.last_beat, run.ended
            # only error lines: a game may print "Cannot load", and so may a button text in our own lines
            fail_times = [t for t, x in run.lines if ERROR_RE.match(x) and LOAD_FAIL_RE.search(x)]
        # A script that fails to load never gets better, and Godot may still
        # exit 0. Give the game 3 s to print the rest, then stop.
        if fail_times and now - run.t0 - fail_times[0] > 3 and not ended:
            return "script did not load"
        if not started and now - run.t0 > args.startup:
            return "startup"
        if started and not ended and last is not None and now - last > args.hang:
            return "hang"
        if ended and now - last > 10:
            return "slow exit"
        if now - run.t0 > hard_limit:
            return "time limit"
    return None


def import_project(godot, proj, timeout=180):
    """Build the .godot cache when the project has none (headless import)."""
    if (Path(proj) / ".godot").exists():
        return
    proc = launch([godot, "--headless", "--import", "--path", str(proj)], str(proj), subprocess.DEVNULL)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        pass
    finally:
        if proc.poll() is None:
            kill_group(proc)
            proc.wait()


def save_parents(lines):
    """The folders that save folders are in: the expected one and the one Godot reported.

    They are inside the home folder, so their path can show the user's name."""
    paths = {data_dir()}
    for _t, text in lines:
        if text.startswith("MONKEY_USERDIR "):
            paths.add(Path(text[len("MONKEY_USERDIR "):]).parent)
    return [str(p) for p in paths if len(p.parts) > 2]  # never "/" or "/x", which are in every other path


def cleaner(proj, saves=()):
    """Return a function that hides these paths in a text. The real paths are looked up once, not for every line."""
    names = {str(proj): "<project>", os.path.realpath(str(proj)): "<project>"}
    for path in saves:
        names[path] = names[os.path.realpath(path)] = "<saves>"
    # longest first, because one path can be the end of the other; Godot prints "/" on Windows too
    swaps = [(p, names[path]) for path in sorted(names, key=len, reverse=True) for p in (path, path.replace("\\", "/"))]

    def clean(text):
        for path, name in swaps:
            text = text.replace(path, name)
        return text
    return clean


def analyse(run, returncode, killed, proj, args, window):
    """Turn raw lines into findings."""
    findings = {}
    order = []

    def add(kind, message, t, step, input_text):
        key = (kind, "\n".join(message.splitlines()[:2]))
        if key not in findings:
            findings[key] = {"type": kind, "message": message, "count": 0,
                             "first_seen_s": round(t, 1), "after_input": step,
                             "input": input_text}
            order.append(key)
        findings[key]["count"] += 1

    step, last_input = 0, ""
    inputs = []
    stuck_ms = 0
    steps = 0
    display = None
    sig = None
    lines = run.lines
    clean = cleaner(proj, save_parents(lines))
    dead = any(DEATH_RE.match(x) for _t, x in lines)
    i = 0
    while i < len(lines):
        t, text = lines[i]
        text = clean(text)
        # next to Godot's own crash line, other crash words are the game's text or its own crash message
        crash = DEATH_RE.match(text) if dead else CRASH_RE.search(text) and not FRAME_RE.match(text)
        if re.match(r"MONKEY_INPUT \d+\b", text):  # a killed game can leave half a line
            parts = text.split(" ", 2)
            step = int(parts[1])
            steps = max(steps, step)
            last_input = parts[2] if len(parts) > 2 else ""
            inputs.append(text[len("MONKEY_INPUT "):])
        elif text.startswith("MONKEY_BEAT"):
            m = re.search(r"step=(\d+) stuck_ms=(\d+)", text)
            if m:
                steps = max(steps, int(m.group(1)))
                stuck_ms = max(stuck_ms, int(m.group(2)))
        elif text.startswith("MONKEY_START"):
            m = re.search(r"display=(\S+) signature=(\S+)", text)
            if m:
                display, sig = m.group(1), m.group(2)
        elif text.startswith("MONKEY_END"):
            m = re.search(r"steps=(\d+) stuck_ms=(\d+)", text)
            if m:
                steps = int(m.group(1))
                stuck_ms = max(stuck_ms, int(m.group(2)))
        elif ERROR_RE.match(text) or crash:
            msg = text
            j = i + 1
            while j < len(lines) and lines[j][1].startswith("   "):
                extra = clean(lines[j][1])
                if AUTOLOAD_DIR not in extra:  # hide the monkey's own stack frames
                    msg += "\n" + extra
                j += 1
            kind = "crash" if crash else (
                "script error" if "SCRIPT ERROR" in text else "engine error")
            add(kind, msg, t, step, last_input)
            i = j
            continue
        i += 1

    if dead and killed != "script did not load":
        pass  # one death, one finding: the log already says why the process died, froze or ended with a code
    elif killed == "hang":
        add("hang", "No frame for more than %s seconds. The game was stopped." % args.hang,
            lines[-1][0] if lines else 0, step, last_input)
    elif killed == "script did not load":
        add("script load failure", "An error line is about loading: a script or resource that did not load, "
            "or the game's own push_error(). The run was stopped early.", 0, step, last_input)
    elif killed == "startup":
        add("could not finish", "No first frame within %s seconds. The game froze while loading, or it needs "
            "a higher --startup." % args.startup, 0, step, last_input)
    elif killed in ("time limit", "slow exit"):
        add("could not finish", "Run stopped by the time limit (%s)." % killed, 0, step, last_input)
    elif returncode is not None and returncode < 0 and not killed:
        add("crash", "The game process died with signal %d." % -returncode, 0, step, last_input)
    elif returncode is not None and returncode >= 0xC0000000 and not killed:  # Windows has no signals
        add("crash", "The game process died with Windows error 0x%08X." % returncode, 0, step, last_input)
    elif returncode not in (0, None) and not killed:
        add("exit code", "The game exited with code %d." % returncode, 0, step, last_input)

    stuck_s = round(stuck_ms / 1000.0, 1)
    if sig == "pixels" and stuck_s >= args.stuck:
        add("stuck screen", "The screen did not change for %.1f seconds while input arrived." % stuck_s,
            0, step, "")
    game_quit_early = (not run.ended) and killed is None and returncode == 0
    return {
        "findings": [findings[k] for k in order],
        "steps": steps,
        "inputs": inputs,
        "stuck_longest_s": stuck_s,
        "stuck_basis": {"pixels": "screen pixels", "tree": "scene tree state (no window)"}.get(sig, "unknown"),
        "display": display,
        "started": run.started,
        "finished_normally": run.ended,
        "game_quit_early": game_quit_early,
    }


def out_problem(outdir):
    """Say why the report must not go there, or None. Only our own old report is overwritten."""
    outdir = Path(outdir)
    near = outdir  # the folder itself, or the closest one above it that exists
    while not os.path.lexists(near) and near != near.parent:
        near = near.parent
    if not near.is_dir():
        return "cannot use --out %s: %s is not a folder" % (outdir, near)
    if not os.access(near, os.W_OK | os.X_OK):
        return "cannot use --out %s: no permission to write in %s. Choose another --out" % (outdir, near)
    missing = outdir.parts[len(near.parts):]
    for path in [outdir / "report.json"] + [near / name for name in missing]:
        try:  # mkdir would only fail after the whole game was played
            os.lstat(path)
        except OSError as e:
            if e.errno == errno.ENAMETOOLONG:
                return "cannot use --out %s: the name is too long. Choose another --out" % outdir
    there = [outdir / n for n in ("report.json", "report.md", "godot.log") if os.path.lexists(outdir / n)]
    try:
        ours = not there or json.loads(
            (outdir / "report.json").read_text(encoding="utf-8"))["tool"].startswith("godot-monkey ")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        ours = False
    if not ours or any(p.is_symlink() for p in there):
        return "%s already exists and is not a godot-monkey report. Choose another --out" % there[0]
    locked = [p for p in there if not os.access(p, os.W_OK)]
    if locked:
        return "cannot use --out %s: no permission to replace %s. Choose another --out" % (outdir, locked[0])
    return None


def write_report(outdir, data):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "report.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    f = data["findings"]
    md = ["# godot-monkey report", "",
          "- Project: %s" % data["project"],
          "- Seed: %d (run again with `--seed %d` for the same planned inputs)" % (data["seed"], data["seed"]),
          "- Godot: %s" % data["godot_version"],
          "- Ran: %.1f s of %s s, %d inputs" % (data["seconds_run"], data["seconds_requested"], data["steps"]),
          "- Longest stretch with no visible progress: %.1f s (measured on %s)" % (
              data["stuck_longest_s"], data["stuck_basis"]),
          "- Result: **%s**" % data["status"], ""]
    if data.get("note"):
        md += [data["note"], ""]
    if f:
        md += ["## Findings (%d)" % len(f), ""]
        for n, item in enumerate(f, 1):
            md.append("%d. **%s** (seen %d time%s, first at %.1f s%s)" % (
                n, item["type"], item["count"], "" if item["count"] == 1 else "s",
                item["first_seen_s"],
                ", after input %d `%s`" % (item["after_input"], item["input"]) if item["after_input"] else ""))
            md += ["", "   ```", *["   " + x for x in item["message"].splitlines()], "   ```", ""]
    else:
        md += ["No problems found in this run.", ""]
    # a Linux folder name need not be valid text
    (outdir / "report.md").write_text("\n".join(md), encoding="utf-8", errors="backslashreplace")


def build_parser():
    p = argparse.ArgumentParser(
        prog="godot-monkey",
        description="Send random taps, clicks, swipes, keys and actions to a Godot 4 project and report what breaks.")
    p.add_argument("project", help="folder that holds project.godot (it is never modified)")
    p.add_argument("--seconds", type=play_time, default=30, help="how long to play, 1 or more (default 30)")
    p.add_argument("--seed", type=int, default=None, help="random seed (default: a random one, printed)")
    p.add_argument("--hang", type=play_time, default=5, help="seconds without a frame that count as a hang (default 5)")
    p.add_argument("--stuck", type=play_time, default=10,
                   help="seconds without screen change that count as stuck, window mode only (default 10)")
    p.add_argument("--interval", type=count, default=50, help="milliseconds between inputs (default 50)")
    p.add_argument("--steps", type=count, default=0, help="stop after this many inputs (default: use --seconds)")
    p.add_argument("--window", action="store_true", help="open a real window instead of --headless")
    p.add_argument("--out", default="monkey-report", help="folder for report.md, report.json and godot.log (default monkey-report)")
    p.add_argument("--godot", default=None, help="the Godot 4 program (or Godot.app). If it cannot be used, no other is tried")
    p.add_argument("--startup", type=play_time, default=60, help="seconds to wait for the first frame (default 60)")
    p.add_argument("--keep", action="store_true", help="keep the temporary project copy")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--log", default=None, help="write all messages to this new file, not the screen (for the editor addon)")
    p.add_argument("--version", action="version", version="godot-monkey " + __version__)
    return p


def count(text):
    """--steps and --interval: a number below 0 would be ignored without a word."""
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more, not %s" % text)
    return value


def play_time(text):
    """--seconds: under 1 second the run would end before any input and look clean.

    Also for --hang, --startup and --stuck: nan or inf would never stop a frozen game, 0 would blame a good one."""
    value = float(text)
    if not 1 <= value < float("inf"):
        raise argparse.ArgumentTypeError("must be 1 or more, not %s" % text)
    return value


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.log:
        try:  # "x": never write over a file that is already there
            sys.stdout = sys.stderr = open(args.log, "x", encoding="utf-8", buffering=1)
        except OSError as e:
            print("godot-monkey: cannot use --log %s: %s" % (args.log, e.strerror), file=sys.stderr)
            return 2
    if hasattr(sys.stdout, "reconfigure"):  # a Windows pipe or file may not be able to hold every letter
        sys.stdout.reconfigure(errors="backslashreplace")
    say = (lambda *a: None) if args.quiet else (lambda *a: print(*a, file=sys.stderr))
    project = Path(args.project)
    try:
        problem = project_problem(project)
    except OSError as e:  # no permission, or a name that is too long
        problem = "cannot open %s: %s" % (project, e.strerror)
    godot = None if problem else find_godot(args.godot)
    if not problem and not godot:
        problem = no_godot_message(args.godot)
    problem = problem or out_problem(args.out)
    if problem:
        print("godot-monkey: %s" % problem, file=sys.stderr)
        return 2
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(1, 2**31)
    run = Run()
    # Closing the terminal, Ctrl-\ or `kill` must clean up like Ctrl-C does. An ignored signal (nohup) stays ignored.
    stops = [getattr(signal, n) for n in ("SIGTERM", "SIGHUP", "SIGQUIT", "SIGBREAK") if hasattr(signal, n)]
    stops = [s for s in stops if signal.getsignal(s) == signal.SIG_DFL]
    for s in stops:
        signal.signal(s, signal.default_int_handler)
    on_int = signal.getsignal(signal.SIGINT)
    workdir = tempfile.mkdtemp(prefix=USER_DIR_PREFIX)
    try:
        version, problem = check_godot(godot)  # in here, so that Ctrl-C is handled during a slow first start
        if problem:
            print("godot-monkey: %s" % problem, file=sys.stderr)
            return 2
        try:
            proj = make_copy(project, workdir, seed, args)
        except (OSError, UnicodeDecodeError) as e:
            print("godot-monkey: could not copy the project: %s" % e, file=sys.stderr)
            return 2
        say("importing project ..." if not (proj / ".godot").exists() else "using existing .godot cache")
        import_project(godot, proj)
        say("playing for %s s with seed %d ..." % (args.seconds, seed))
        print("seed: %d" % seed, flush=True)
        started_at = time.monotonic()
        rc, killed = run_godot(godot, proj, args, run)
        played_s = time.monotonic() - started_at
        result = analyse(run, rc, killed, proj, args, args.window)
        clean = cleaner(proj, save_parents(run.lines))
        raw_log = "\n".join("%7.2f %s" % (t, clean(x)) for t, x in run.lines) + "\n"
    except KeyboardInterrupt:
        print("godot-monkey: stopped, no report written.", file=sys.stderr)
        return 130
    except OSError as e:  # on Windows every file looks executable, so find_godot cannot tell
        print("godot-monkey: could not run %s: %s" % (godot, e), file=sys.stderr)
        return 2
    finally:
        for s in stops + [signal.SIGINT]:  # a second Ctrl-C must not cut the cleanup short
            signal.signal(s, signal.SIG_IGN)
        left = remove_user_dir(Path(workdir).name, run.lines)
        if args.keep and os.listdir(workdir):  # empty if Godot was refused
            print("kept: %s" % workdir)
        else:
            left += [] if delete_tree(workdir) else [workdir]
        for path in left:
            print("godot-monkey: could not delete %s" % path, file=sys.stderr)
        if run.outlived:
            print("godot-monkey: a program started by the game is still running.", file=sys.stderr)
        for s in stops:
            signal.signal(s, signal.SIG_DFL)
        signal.signal(signal.SIGINT, on_int)
    if not result["started"] and not result["findings"]:
        print("godot-monkey: the game never started and printed no errors. Could not run.", file=sys.stderr)
        return 2
    problems = bool(result["findings"])
    note = ""
    if result["game_quit_early"]:
        note = "The game quit by itself before the time was up, so the run is not a full test."
    no_input = result["finished_normally"] and not result["steps"]
    if no_input:
        note = "No input was sent before the time was up, so this is not a test. Use a higher --seconds."
    data = {
        "tool": "godot-monkey " + __version__,
        "project": Path(os.path.abspath(project)).name or str(project),
        "seed": seed,
        "godot_version": version,
        "seconds_requested": args.seconds,
        "seconds_run": round(played_s, 1),
        "steps": result["steps"],
        "stuck_longest_s": result["stuck_longest_s"],
        "stuck_basis": result["stuck_basis"],
        "status": "problems found" if problems else "quit early" if result["game_quit_early"]
                  else "no input" if no_input else "clean",
        "note": note,
        "findings": result["findings"],
        "inputs": result["inputs"][:200],
    }
    for item in data["findings"]:  # first, so a full disk cannot lose them
        print("%s: %s" % (item["type"], item["message"].splitlines()[0]))
    try:
        write_report(args.out, data)
        (Path(args.out) / "godot.log").write_text(raw_log, encoding="utf-8")
        where = "Report: %s" % (Path(args.out) / "report.md")
    except OSError as e:
        where = "No full report: %s" % e
    print("%d finding(s), %d inputs, stuck %.1f s. %s" % (
        len(data["findings"]), data["steps"], data["stuck_longest_s"], where))
    if note:
        print("note: %s" % note)
    return 1 if problems else 2 if result["game_quit_early"] or no_input or where.startswith("No") else 0


if __name__ == "__main__":
    sys.exit(main())

"""godot-monkey: send random input to a Godot 4 project and report what breaks."""
import argparse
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

from . import __version__

AUTOLOAD_DIR = "_godot_monkey"
MAC_APP = "/Applications/Godot.app/Contents/MacOS/Godot"

ERROR_RE = re.compile(
    r"^(SCRIPT ERROR|USER SCRIPT ERROR|ERROR|USER ERROR|SHADER ERROR|Parse Error|FATAL)\b[: ]"
)
LOAD_FAIL_RE = re.compile(r"Failed to load script|Parse Error|Cannot load|Failed loading resource")
CRASH_RE = re.compile(r"handle_crash|Program crashed|CrashHandlerException")


def find_godot(explicit=None):
    """Return a Godot executable path, or None. Order: --godot, GODOT, PATH, macOS app."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("GODOT"):
        candidates.append(os.environ["GODOT"])
    for name in ("godot", "godot4", "Godot"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    candidates.append(MAC_APP)
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            # absolute, because Godot is started from inside the temporary copy
            return os.path.abspath(c)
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


USER_DIR_PREFIX = "godot-monkey-"


def isolate_user_dir(text, name):
    """Point user:// at a throwaway folder, so random play cannot touch real saves."""
    keys = ("config/use_custom_user_dir", "config/custom_user_dir_name")
    lines = [x for x in text.splitlines() if not x.strip().startswith(keys)]
    entry = ["config/use_custom_user_dir=true", 'config/custom_user_dir_name="%s"' % name]
    for i, line in enumerate(lines):
        if line.strip() == "[application]":
            lines[i + 1:i + 1] = entry
            return "\n".join(lines) + "\n"
    return "\n".join(lines).rstrip("\n") + "\n\n[application]\n\n" + "\n".join(entry) + "\n"


def remove_user_dir(lines):
    """Delete the throwaway save folder the run reported. Only ever one of ours."""
    for _t, text in lines:
        if text.startswith("MONKEY_USERDIR "):
            path = Path(text[len("MONKEY_USERDIR "):])
            if path.name.startswith(USER_DIR_PREFIX) and path.is_dir():
                shutil.rmtree(path, ignore_errors=True)


def make_copy(project, workdir, seed, args):
    dest = Path(workdir) / "project"
    # Links are followed, so nothing in the copy can write through to the original.
    shutil.copytree(project, dest, ignore_dangling_symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "monkey-report"))
    pg = dest / "project.godot"
    text = isolate_user_dir(pg.read_text(encoding="utf-8"), Path(workdir).name)
    pg.write_text(patch_project_godot(text), encoding="utf-8")
    (dest / "override.cfg").unlink(missing_ok=True)
    inj = dest / AUTOLOAD_DIR
    inj.mkdir(exist_ok=True)
    shutil.copy(Path(__file__).with_name("monkey.gd"), inj / "monkey.gd")
    cfg = {
        "seed": seed,
        "seconds": args.seconds,
        "interval_ms": args.interval,
        "start_delay_ms": 500,
        "max_steps": args.steps,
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

    def feed(self, stream):
        for raw in iter(stream.readline, ""):
            text = raw.rstrip("\n")
            now = time.monotonic()
            with self.lock:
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
    except AttributeError:
        proc.kill()


def launch(cmd, cwd):
    kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True,
              "errors": "replace", "cwd": cwd, "bufsize": 1}
    if hasattr(os, "setsid"):
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def run_godot(godot, proj, args):
    """Start the game, watch it, return (Run, returncode, reason_killed)."""
    cmd = [godot]
    if not args.window:
        cmd.append("--headless")
    cmd += ["--path", str(proj)]
    run = Run()
    proc = launch(cmd, str(proj))
    t = threading.Thread(target=run.feed, args=(proc.stdout,), daemon=True)
    t.start()
    killed = None
    hard_limit = args.startup + args.seconds + args.hang + 10
    while proc.poll() is None:
        time.sleep(0.2)
        now = time.monotonic()
        with run.lock:
            started, last, ended = run.started, run.last_beat, run.ended
            fail_times = [t for t, x in run.lines if LOAD_FAIL_RE.search(x)]
        # A script that fails to load never gets better, and Godot may still
        # exit 0. Give the game 3 s to print the rest, then stop.
        if fail_times and now - run.t0 - fail_times[0] > 3 and not ended:
            killed = "script did not load"
        elif not started and now - run.t0 > args.startup:
            killed = "startup"
        elif started and not ended and last is not None and now - last > args.hang:
            killed = "hang"
        elif ended and now - last > 10:
            killed = "slow exit"
        elif now - run.t0 > hard_limit:
            killed = "time limit"
        if killed:
            kill_group(proc)
            break
    proc.wait()
    t.join(timeout=3)
    proc.stdout.close()
    return run, proc.returncode, killed


def import_project(godot, proj, timeout=180):
    """Build the .godot cache when the project has none (headless import)."""
    if (Path(proj) / ".godot").exists():
        return ""
    cmd = [godot, "--headless", "--import", "--path", str(proj)]
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", timeout=timeout, cwd=str(proj)).stdout
    except subprocess.TimeoutExpired:
        return "import timed out"
    return out


def clean_text(text, proj):
    return text.replace(str(proj), "<project>").replace(os.path.realpath(str(proj)), "<project>")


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
    i = 0
    while i < len(lines):
        t, text = lines[i]
        text = clean_text(text, proj)
        if text.startswith("MONKEY_INPUT"):
            parts = text.split(" ", 2)
            step = int(parts[1])
            last_input = parts[2] if len(parts) > 2 else ""
            inputs.append(text[len("MONKEY_INPUT "):])
        elif text.startswith("MONKEY_BEAT"):
            m = re.search(r"step=(\d+) stuck_ms=(\d+)", text)
            if m:
                steps = int(m.group(1))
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
        elif ERROR_RE.match(text) or CRASH_RE.search(text):
            msg = text
            j = i + 1
            while j < len(lines) and lines[j][1].startswith("   "):
                extra = clean_text(lines[j][1], proj)
                if AUTOLOAD_DIR not in extra:  # hide the monkey's own stack frames
                    msg += "\n" + extra
                j += 1
            kind = "crash" if CRASH_RE.search(text) else (
                "script error" if "SCRIPT ERROR" in text else "engine error")
            add(kind, msg, t, step, last_input)
            i = j
            continue
        i += 1

    if killed == "hang":
        add("hang", "No frame for more than %s seconds. The game was stopped." % args.hang,
            lines[-1][0] if lines else 0, step, last_input)
    elif killed == "script did not load":
        add("script load failure", "A script failed to load. The run was stopped early.", 0, step, last_input)
    elif killed in ("startup", "time limit", "slow exit"):
        add("could not finish", "Run stopped by the time limit (%s)." % killed, 0, step, last_input)
    elif returncode is not None and returncode < 0 and not killed:
        add("crash", "The game process died with signal %d." % -returncode, 0, step, last_input)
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
    (outdir / "report.md").write_text("\n".join(md), encoding="utf-8")


def build_parser():
    p = argparse.ArgumentParser(
        prog="godot-monkey",
        description="Send random taps, clicks, swipes, keys and actions to a Godot 4 project and report what breaks.")
    p.add_argument("project", help="folder that holds project.godot (it is never modified)")
    p.add_argument("--seconds", type=float, default=30, help="how long to play (default 30)")
    p.add_argument("--seed", type=int, default=None, help="random seed (default: a random one, printed)")
    p.add_argument("--hang", type=float, default=5, help="seconds without a frame that count as a hang (default 5)")
    p.add_argument("--stuck", type=float, default=10,
                   help="seconds without screen change that count as stuck, window mode only (default 10)")
    p.add_argument("--interval", type=int, default=50, help="milliseconds between inputs (default 50)")
    p.add_argument("--steps", type=int, default=0, help="stop after this many inputs (default: use --seconds)")
    p.add_argument("--window", action="store_true", help="open a real window instead of --headless")
    p.add_argument("--out", default="monkey-report", help="folder for report.md and report.json")
    p.add_argument("--godot", default=None, help="path to the Godot 4 executable")
    p.add_argument("--startup", type=float, default=60, help="seconds to wait for the game to start (default 60)")
    p.add_argument("--keep", action="store_true", help="keep the temporary project copy")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--version", action="version", version="godot-monkey " + __version__)
    return p


def godot_version(godot):
    try:
        out = subprocess.run([godot, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, timeout=30).stdout.strip().splitlines()
        return out[-1] if out else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def main(argv=None):
    args = build_parser().parse_args(argv)
    say = (lambda *a: None) if args.quiet else (lambda *a: print(*a, file=sys.stderr))
    project = Path(args.project)
    if not (project / "project.godot").is_file():
        print("godot-monkey: no project.godot in %s" % project, file=sys.stderr)
        return 2
    godot = find_godot(args.godot)
    if not godot:
        print("godot-monkey: Godot not found. Set GODOT, use --godot, or put godot on PATH.", file=sys.stderr)
        return 2
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(1, 2**31)
    print("seed: %d" % seed)
    workdir = tempfile.mkdtemp(prefix="godot-monkey-")
    try:
        proj = make_copy(project, workdir, seed, args)
        say("importing project ..." if not (proj / ".godot").exists() else "using existing .godot cache")
        import_project(godot, proj)
        say("playing for %s s with seed %d ..." % (args.seconds, seed))
        started_at = time.monotonic()
        run, rc, killed = run_godot(godot, proj, args)
        played_s = time.monotonic() - started_at
        remove_user_dir(run.lines)
        result = analyse(run, rc, killed, proj, args, args.window)
        raw_log = "\n".join("%7.2f %s" % (t, clean_text(x, proj)) for t, x in run.lines) + "\n"
    finally:
        if args.keep:
            print("kept: %s" % workdir)
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    if not result["started"] and not result["findings"]:
        print("godot-monkey: the game never started and printed no errors. Could not run.", file=sys.stderr)
        return 2
    problems = bool(result["findings"])
    note = ""
    if result["game_quit_early"]:
        note = "The game quit by itself before the time was up, so the run is not a full test."
    data = {
        "tool": "godot-monkey " + __version__,
        "project": project.name or str(project),
        "seed": seed,
        "godot_version": godot_version(godot),
        "seconds_requested": args.seconds,
        "seconds_run": round(played_s, 1),
        "steps": result["steps"],
        "stuck_longest_s": result["stuck_longest_s"],
        "stuck_basis": result["stuck_basis"],
        "status": "problems found" if problems else "quit early" if result["game_quit_early"] else "clean",
        "note": note,
        "findings": result["findings"],
        "inputs": result["inputs"][:200],
    }
    write_report(args.out, data)
    (Path(args.out) / "godot.log").write_text(raw_log, encoding="utf-8")
    for item in data["findings"]:
        print("%s: %s" % (item["type"], item["message"].splitlines()[0]))
    print("%d finding(s), %d inputs, stuck %.1f s. Report: %s" % (
        len(data["findings"]), data["steps"], data["stuck_longest_s"], Path(args.out) / "report.md"))
    if note:
        print("note: %s" % note)
    return 1 if problems else 2 if result["game_quit_early"] else 0


if __name__ == "__main__":
    sys.exit(main())

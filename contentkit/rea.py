"""Reverse engineering for contentkit, powered by REA (Reverse Engineer Anything, MIT,
https://github.com/morluto/rea) for apps and websites, and contentkit's own analysers for media.

    contentkit reverse <target> [-o research/reverse/<name>]
        a video link or file   -> contentkit reference analyze (shots, timing, text, beat, hook)
        a web page link        -> REA through a private Chrome: DOM, scripts, libraries,
                                  network, fonts/media resources, plus a full-page screenshot
        a .har / .saz capture  -> REA inspect-web-network-capture
        a Playwright trace.zip -> REA inspect-playwright-trace
        an app folder / .asar  -> REA analyze-javascript-application (Electron / JS apps)
        any other file         -> REA inspect-artifact (archives, packages, binaries, GLB ...)
      Writes evidence JSON from each tool and REVERSE.md: what was found, and which contentkit
      feature rebuilds it.
    contentkit rea setup | doctor | mcp-config | -- <any rea command and flags>

REA needs Node.js 22.23.4+/24.22.1+; contentkit keeps a private, SHA-256-checked Node and a
pinned REA in ~/.contentkit/tools (the system Node is left alone). The pins are deliberate:
raise REA_VERSION after reading REA's changelog, then `contentkit rea setup`.

Use it on what you may examine: public pages, your own apps and files, reference media. REA's
DISCLAIMER and most app licences forbid copying proprietary code or assets or getting around
protections; the output here is for learning how a feature works and building your own version.
"""
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

TOOLS = Path.home() / ".contentkit" / "tools"
NODE_VERSION = "v24.24.0"           # LTS "Krypton", 2026-12-07
REA_VERSION = "7.0.0"
NODE_DIR = TOOLS / f"node-{NODE_VERSION}"
REA_DIR = TOOLS / "rea"
BROWSER_PROFILE = Path.home() / ".contentkit" / "rea-browser"

VIDEO_HOSTS = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "fb.watch",
               "vimeo.com", "twitch.tv", "kick.com", "x.com", "twitter.com", "reddit.com", "v.redd.it")
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi", ".gif"}


class ReaError(RuntimeError):
    pass


def _log(msg):
    print(f"[rea] {msg}", flush=True)


# ---------------------------------------------------------------- managed runtime

def _node_platform():
    system = {"Linux": "linux", "Darwin": "darwin"}.get(platform.system())
    arch = {"x86_64": "x64", "AMD64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine())
    if not system or not arch:
        raise ReaError(f"no managed Node for {platform.system()} {platform.machine()}")
    return f"{system}-{arch}"


def node_bin():
    return NODE_DIR / "bin" / "node"


def _env():
    env = dict(os.environ)
    env["PATH"] = f"{NODE_DIR / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    env.setdefault("NO_UPDATE_NOTIFIER", "1")
    return env


def _install_node():
    name = f"node-{NODE_VERSION}-{_node_platform()}.tar.xz"
    base = f"https://nodejs.org/dist/{NODE_VERSION}/"
    _log(f"downloading {name}")
    sums = urllib.request.urlopen(base + "SHASUMS256.txt", timeout=60).read().decode()
    want = next((l.split()[0] for l in sums.splitlines() if l.endswith("  " + name)), None)
    if not want:
        raise ReaError(f"{name} is not in nodejs.org's SHASUMS256.txt")
    TOOLS.mkdir(parents=True, exist_ok=True)
    tmp = TOOLS / (name + ".part")
    with urllib.request.urlopen(base + name, timeout=300) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    got = hashlib.sha256(tmp.read_bytes()).hexdigest()
    if got != want:
        tmp.unlink()
        raise ReaError(f"Node download checksum mismatch ({got} != {want})")
    stage = TOOLS / f".node-stage-{os.getpid()}"
    shutil.rmtree(stage, ignore_errors=True)
    with tarfile.open(tmp) as t:
        t.extractall(stage, filter="data")
    tmp.unlink()
    shutil.rmtree(NODE_DIR, ignore_errors=True)
    (stage / name.removesuffix(".tar.xz")).rename(NODE_DIR)
    shutil.rmtree(stage, ignore_errors=True)


def _rea_package():
    return REA_DIR / "node_modules" / "rea-agents"


def installed_version():
    pkg = _rea_package() / "package.json"
    return json.loads(pkg.read_text())["version"] if pkg.exists() else None


def entry():
    pkg = json.loads((_rea_package() / "package.json").read_text())
    b = pkg.get("bin")
    rel = b if isinstance(b, str) else (b.get("rea") or next(iter(b.values())))
    return _rea_package() / rel


def setup(force=False):
    if force or not node_bin().exists():
        _install_node()
    if force or installed_version() != REA_VERSION:
        REA_DIR.mkdir(parents=True, exist_ok=True)
        _log(f"installing rea-agents@{REA_VERSION}")
        npm = NODE_DIR / "bin" / "npm"
        r = subprocess.run([str(npm), "install", "--prefix", str(REA_DIR), "--no-fund", "--no-audit",
                            "--save-exact", f"rea-agents@{REA_VERSION}"],
                           env=_env(), capture_output=True, text=True, timeout=900)
        if r.returncode:
            raise ReaError("npm install failed:\n" + (r.stderr or r.stdout)[-1500:])
    _log(f"ready: node {NODE_VERSION}, rea {installed_version()} ({entry()})")


def ensure():
    if not node_bin().exists() or installed_version() != REA_VERSION:
        setup()


def run(args, timeout=600, out_file=None, check=True):
    """Run a REA CLI command. With out_file, stdout (the Evidence) is written there."""
    ensure()
    cmd = [str(node_bin()), str(entry()), *map(str, args)]
    with open(out_file, "w") if out_file else open(os.devnull, "w") as sink:
        r = subprocess.run(cmd, env=_env(), stdout=sink if out_file else subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, timeout=timeout)
    if check and r.returncode not in (0,):
        raise ReaError(f"rea {args[0]} exited {r.returncode}: {(r.stderr or '').strip()[-800:]}")
    return r


def passthrough(args):
    ensure()
    return subprocess.call([str(node_bin()), str(entry()), *args], env=_env())


def mcp_config():
    """The stdio MCP registration for this machine's managed REA (for .mcp.json)."""
    ensure()
    return {"command": str(node_bin()), "args": [str(entry()), "mcp"]}


def doctor():
    ensure()
    print(f"node  {node_bin()}  ({subprocess.run([str(node_bin()), '--version'], capture_output=True, text=True).stdout.strip()})")
    print(f"rea   {entry()}  ({installed_version()})")
    return passthrough(["--version"])


# ---------------------------------------------------------------- routing

def classify(target):
    if re.match(r"https?://", target):
        host = urlparse(target).netloc.lower().removeprefix("www.").removeprefix("m.")
        return "video" if any(host == h or host.endswith("." + h) for h in VIDEO_HOSTS) else "web"
    p = Path(target)
    if not p.exists():
        raise ReaError(f"not a link and no such file: {target}")
    suf = p.suffix.lower()
    if suf in VIDEO_EXT:
        return "video"
    if suf in (".har", ".saz"):
        return "capture"
    if suf == ".zip":
        try:
            with zipfile.ZipFile(p) as z:
                if any(n.endswith(".trace") for n in z.namelist()):
                    return "trace"
        except zipfile.BadZipFile:
            pass
    if suf == ".asar" or (p.is_dir() and ((p / "package.json").exists()
                                         or any(p.glob("**/app.asar")) or any(p.glob("**/*.js")))):
        return "js-app"
    return "artifact"


def _slug(target):
    if re.match(r"https?://", target):
        u = urlparse(target)
        s = (u.netloc.removeprefix("www.") + u.path).strip("/")
    else:
        s = Path(target).stem
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")[:60] or "target"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _chrome():
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser"):
        if shutil.which(name):
            return shutil.which(name)
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if Path(mac).exists():
        return mac
    raise ReaError("no Chrome-family browser found")


def _web(url, out, observe_ms, headless):
    """Start a private Chrome on a loopback debugging port, let REA observe the page, then stop it."""
    port = _free_port()
    endpoint = f"http://127.0.0.1:{port}"
    BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
    args = [_chrome(), f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={BROWSER_PROFILE}", "--password-store=basic", "--no-first-run",
            "--no-default-browser-check", "--window-size=1440,900"]
    if headless:
        args.append("--headless=new")
    proc = subprocess.Popen(args + [url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(endpoint + "/json/version", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise ReaError("Chrome's debugging port never opened")
        time.sleep(6)  # let the page load and its animations start
        targets = json.loads(urllib.request.urlopen(endpoint + "/json/list", timeout=5).read())
        pages = [t for t in targets if t.get("type") == "page" and t.get("url", "").startswith("http")]
        if not pages:
            raise ReaError("the page did not load in Chrome")
        page = next((t for t in pages if t["url"].rstrip("/") == url.rstrip("/")), pages[0])
        tid = page["id"]
        _log("inspect-web-page (DOM, scripts, resources, network)")
        run(["inspect-web-page", endpoint, tid, "--observation-ms", observe_ms, "--detail", "complete", "--json"],
            out_file=out / "web-page.json")
        _log("analyze-web-bundle (script chunks, routes, endpoints)")
        run(["analyze-web-bundle", endpoint, tid, "--json"], out_file=out / "web-bundle.json", check=False)
        _log("design capture (palette, type, motion, libraries, screenshot, scroll video)")
        from . import rea_design
        try:
            rea_design.capture(endpoint, out, _log)
        except Exception as e:   # the REA evidence above still stands
            _log(f"design capture failed: {str(e).splitlines()[0][:160]}")
        return {"page": page["url"], "title": page.get("title")}
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


def reverse(target, out=None, observe_ms=4000, headless=False, transcribe=False):
    kind = classify(target)
    out = Path(out or Path("research") / "reverse" / _slug(target))
    out.mkdir(parents=True, exist_ok=True)
    _log(f"{kind}: {target} -> {out}")
    meta = {"target": target, "kind": kind, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "rea": REA_VERSION if kind != "video" else None}
    if kind == "video":
        from . import reference
        reference.analyze(target, str(out), transcribe)
    elif kind == "web":
        meta.update(_web(target, out, observe_ms, headless))
    elif kind == "capture":
        run(["inspect-web-network-capture", Path(target).resolve(), "--json"], out_file=out / "capture.json")
    elif kind == "trace":
        run(["inspect-playwright-trace", Path(target).resolve(), "--json"], out_file=out / "trace.json")
    elif kind == "js-app":
        run(["analyze-javascript-application", Path(target).resolve(), "--detail", "complete", "--json"],
            out_file=out / "app.json", timeout=1800)
    else:
        run(["inspect-artifact", Path(target).resolve(), "--json"], out_file=out / "artifact.json", check=False)
    (out / "target.json").write_text(json.dumps(meta, indent=2))
    from .rea_report import write_report
    report = write_report(out, meta)
    _log(f"done: {report}")
    return out

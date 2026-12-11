"""Bulk-download Canva designs from a file of links.

    contentkit canva --login            # once: log in to Canva in the window that opens, then close it
    contentkit canva urls.txt           # download every link in the file

It drives your installed Chrome with its own profile (~/.contentkit/canva-profile), so it sees
exactly what you see when logged in: your designs, your team's, and designs others shared with
you. Each design is downloaded through Canva's own Share -> Download panel.

urls.txt: one link per line; blank lines and lines starting with # are ignored. Handles
  canva.com/design/<id>/edit           your / your team's designs
  canva.com/design/<id>/<token>/view   shared view links (only if the owner allows downloads)
  canva.link/...                       short links (followed to the design)
  canva.com/templates/...              skipped unless --templates (that adds a copy to your account)

--format auto (default) keeps Canva's suggested type when it is MP4 (video / animated designs)
and picks PNG otherwise. Multi-page PNG exports arrive as a zip and are unpacked.

Output: <out>/<NNN>-<design id>/<files>, plus <out>/manifest.json (finished links are skipped
on a re-run) and <out>/failed.txt (link + reason; a screenshot sits in that link's folder).
--sync HOST:DIR copies the folder there (rsync over ssh) after every design, e.g. to the Mac.
"""
import json
import re
import time
import zipfile
from pathlib import Path

PROFILE = Path.home() / ".contentkit" / "canva-profile"
TYPES = {"png": "PNG", "jpg": "JPG", "pdf": "PDF Standard", "mp4": "MP4 Video", "gif": "GIF"}
TYPE_RE = re.compile(r"^(PNG|JPG|PDF Standard|PDF Print|MP4 Video|GIF|SVG|PPTX)\b")
DESIGN_RE = re.compile(r"/design/([A-Za-z0-9_-]{6,})")


class NeedLogin(RuntimeError):
    pass


def read_urls(path):
    seen, urls = set(), []
    for line in Path(path).read_text().splitlines():
        u = line.strip()
        if not u or u.startswith("#"):
            continue
        if not u.startswith("http"):
            u = "https://" + u
        if u not in seen:
            seen.add(u)
            urls.append(u)
    return urls


def _browser(pw, headless=False):
    PROFILE.mkdir(parents=True, exist_ok=True)
    return pw.chromium.launch_persistent_context(
        str(PROFILE), channel="chrome", headless=headless, accept_downloads=True,
        viewport={"width": 1440, "height": 900},
        ignore_default_args=["--enable-automation"],
        args=["--disable-blink-features=AutomationControlled"])


def login():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = _browser(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.canva.com/login")
        print("Log in to Canva in the Chrome window, then close that window.")
        print("(If Google sign-in refuses this browser, use 'Continue with email'.)")
        try:
            while ctx.pages:
                time.sleep(1)
        except Exception:
            pass
        try:
            ctx.close()
        except Exception:
            pass
    print(f"login saved in {PROFILE}")


def _click_first(page, candidates, timeout=4000):
    """Click the first visible locator from a list of factories; return True if one was clicked."""
    for make in candidates:
        loc = make(page)
        try:
            loc.first.wait_for(state="visible", timeout=timeout)
            loc.first.click()
            return True
        except Exception:
            continue
    return False


def _btn(name):
    """A button by its name; Canva marks its top-bar buttons (Share, File ...) as menu items."""
    return lambda p: p.get_by_role("button", name=name).or_(p.get_by_role("menuitem", name=name))


def _open_download_panel(page):
    """Editor: Share -> Download. Viewer: a Download button, or one behind Share / More."""
    dl = re.compile(r"^Download\b", re.I)
    if _click_first(page, [_btn(dl)], timeout=2500):
        return True
    for opener in (re.compile(r"^Share\b", re.I), re.compile(r"^(More|More actions|…)$", re.I)):
        if _click_first(page, [_btn(opener)], timeout=4000):
            if _click_first(page, [_btn(dl), lambda p: p.get_by_role("menuitem", name=dl),
                                   lambda p: p.get_by_text("Download", exact=True)], timeout=5000):
                return True
            page.keyboard.press("Escape")
    return False


def _current_type(page):
    """The file type Canva preselected in the Download panel (its suggestion for this design)."""
    named = page.get_by_role("combobox", name="File type")
    try:
        if named.first.is_visible():
            m = TYPE_RE.match(named.first.inner_text(timeout=1000).strip())
            if m:
                return m.group(1), named.first
    except Exception:
        pass
    for loc in (page.get_by_role("combobox"), page.get_by_role("button")):
        for i in range(min(loc.count(), 80)):
            el = loc.nth(i)
            try:
                if el.is_visible():
                    m = TYPE_RE.match((el.inner_text(timeout=500) or "").strip())
                    if m:
                        return m.group(1), el
            except Exception:
                continue
    return None, None


def _choose_type(page, want):
    current, box = _current_type(page)
    if want == "auto":
        want = "mp4" if current == "MP4 Video" else "png"
    label = TYPES[want]
    if current == label:
        return want
    if box is None:
        raise RuntimeError("Download panel has no file-type selector")
    box.click()
    opt = re.compile(rf"^{re.escape(label)}\b")
    if not _click_first(page, [lambda p: p.get_by_role("option", name=opt),
                               lambda p: p.get_by_role("menuitemradio", name=opt),
                               lambda p: p.get_by_text(opt)], timeout=5000):
        raise RuntimeError(f"{label} is not offered for this design")
    return want


def _final_download(page, timeout_s):
    with page.expect_download(timeout=timeout_s * 1000) as info:
        btns = page.get_by_role("button", name=re.compile(r"^Download$", re.I))
        btns.nth(btns.count() - 1).click()   # the panel's own button sits last
    return info.value


def _unpack(path, folder):
    if path.suffix.lower() != ".zip":
        return [path]
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/") and ".." not in Path(n).parts]
        for n in names:
            target = folder / Path(n).name
            target.write_bytes(z.read(n))
    path.unlink()
    return [folder / Path(n).name for n in names]


def _resolve_template(page, ctx):
    """Open a template as a copy in your account (Canva's 'Customize this template')."""
    name = re.compile(r"^(Customi[sz]e this template|Use this template|Customi[sz]e)", re.I)
    try:
        with ctx.expect_page(timeout=15000) as new:
            if not _click_first(page, [_btn(name), lambda p: p.get_by_role("link", name=name)]):
                raise RuntimeError("no 'Customize this template' button")
        editor = new.value
    except Exception as e:
        if "/design/" not in page.url:
            raise RuntimeError(f"could not open the template: {e}")
        editor = page
    editor.wait_for_url(DESIGN_RE, timeout=60000)
    return editor


def download_one(ctx, url, folder, fmt, templates, timeout_s):
    page = ctx.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1500)
        if "/templates/" in page.url:
            if not templates:
                raise RuntimeError("template link: rerun with --templates to copy it into your account and download")
            page = _resolve_template(page, ctx)
        if re.search(r"/login|/signup", page.url):
            raise NeedLogin("Canva wants a login: run `contentkit canva --login` first")
        page.wait_for_load_state("load", timeout=60000)
        page.wait_for_timeout(4000)          # the editor keeps loading after 'load'
        if page.get_by_text("That link doesn't work").count():
            raise RuntimeError("Canva says the link doesn't work (deleted, mistyped, or not shared with you)")
        if not _open_download_panel(page):
            try:
                logged_out = page.get_by_role("button", name=re.compile(r"^Log in$", re.I)).first.is_visible()
            except Exception:
                logged_out = False
            if logged_out:
                raise NeedLogin("Canva shows 'Log in': run `contentkit canva --login` first")
            raise RuntimeError("no Download option (view-only link with downloads turned off, "
                               "or no access with this login)")
        page.wait_for_timeout(1000)
        got = _choose_type(page, fmt)
        dl = _final_download(page, timeout_s)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / (dl.suggested_filename or f"design.{got}")
        dl.save_as(target)
        return got, _unpack(target, folder), page.title()
    except Exception:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(folder / "error.png"))
        except Exception:
            pass
        raise
    finally:
        for p in list(ctx.pages):
            if p is not ctx.pages[0]:
                try:
                    p.close()
                except Exception:
                    pass


def _close(ctx):
    try:
        ctx.close()
    except Exception:
        pass


def _sync(out, dest):
    """Mirror the download folder to another machine (e.g. mac:'~/Pictures/canva') (rsync 3.2.4+ keeps spaces in DIR intact)."""
    import subprocess
    r = subprocess.run(["rsync", "-a", f"{out}/", f"{dest.rstrip('/')}/"], capture_output=True, text=True)
    if r.returncode:
        print(f"   sync to {dest} failed: {r.stderr.strip()[:200]}")


def run(urls_file, out="out/canva", fmt="auto", templates=False,
        headless=False, timeout_s=600, pause=2.0, sync=None, max_streak=5):
    from playwright.sync_api import sync_playwright
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    urls = read_urls(urls_file)
    todo = [u for u in urls if u not in manifest]
    print(f"{len(urls)} links, {len(urls) - len(todo)} already downloaded, {len(todo)} to go -> {out}")
    failed, streak = [], 0
    with sync_playwright() as pw:
        ctx = _browser(pw, headless)
        if not ctx.pages:
            ctx.new_page()
        for n, url in enumerate(todo, 1):
            idx = urls.index(url) + 1
            m = DESIGN_RE.search(url) or re.search(r"/templates/(EA[A-Za-z0-9_-]{9})-", url)
            folder = out / f"{idx:03d}-{m.group(1) if m else 'link'}"
            print(f"[{n}/{len(todo)}] {url}")
            got = None
            for attempt in (1, 2):
                try:
                    got, files, title = download_one(ctx, url, folder, fmt, templates, timeout_s)
                    break
                except NeedLogin as e:
                    _close(ctx)
                    raise SystemExit(str(e))
                except Exception as e:
                    reason = str(e).splitlines()[0][:200]
                    if attempt == 1 and "has been closed" in reason:
                        # Chrome went away (window closed, crash, or the machine slept): reopen, retry once
                        print("   browser closed: reopening Chrome")
                        _close(ctx)
                        ctx = _browser(pw, headless)
                        if not ctx.pages:
                            ctx.new_page()
                        continue
                    break
            if got is None:
                print(f"   FAILED: {reason}")
                failed.append((url, reason))
                streak += 1
                if streak >= max_streak:
                    print(f"stopping: {streak} failures in a row (last: {reason})")
                    failed += [(u, "not tried (run stopped)") for u in todo[n:]]
                    break
                continue
            streak = 0
            (folder / "error.png").unlink(missing_ok=True)
            manifest[url] = {"folder": str(folder), "type": got, "title": title,
                             "files": [str(f) for f in files], "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            manifest_path.write_text(json.dumps(manifest, indent=2))
            print(f"   {got}: {', '.join(f.name for f in files)}")
            if sync:
                _sync(out, sync)
            time.sleep(pause)
        _close(ctx)
    (out / "failed.txt").write_text("".join(f"{u}\t{r}\n" for u, r in failed))
    if sync:
        _sync(out, sync)
    print(f"done: {len(todo) - len(failed)} downloaded, {len(failed)} not downloaded"
          + (f" (see {out / 'failed.txt'})" if failed else ""))
    return failed

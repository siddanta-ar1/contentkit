"""Design DNA of a live web page, captured in the same private Chrome that REA observes.

REA records the code side (scripts, chunks, endpoints, DOM structure) with evidence; this
records what a content studio rebuilds: palette, fonts and type scale, the animations that
are running (duration, easing, iterations), CSS transitions and keyframes, animation and UI
libraries, the media the page loads, a full-page screenshot and a scroll-through video.

Outputs in the reverse folder: design.json, page.png, scroll.mp4, brand.draft.yaml.
"""
import colorsys
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

DESIGN_JS = r"""() => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05; };
  const els = [...document.body.querySelectorAll('*')].slice(0, 8000).filter(vis);
  const add = (m, k, w) => { if (k) m[k] = (m[k] || 0) + w; };
  const colors = {}, bgs = {}, fonts = {}, transitions = {};
  const screen = innerWidth * innerHeight;
  for (const el of els) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    const area = Math.min(r.width * r.height, screen * 3);
    const text = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('').length;
    if (!/rgba\(0, 0, 0, 0\)|transparent/.test(s.backgroundColor)) add(bgs, s.backgroundColor, area);
    if (text) {
      add(colors, s.color, text);
      add(fonts, s.fontFamily.split(',')[0].replace(/["']/g, '').trim() + '|' + s.fontWeight, text);
    }
    if (s.transitionDuration && s.transitionDuration !== '0s')
      add(transitions, `${s.transitionProperty} | ${s.transitionDuration} | ${s.transitionTimingFunction}`, 1);
  }
  const typo = {};
  for (const sel of ['h1', 'h2', 'h3', 'p', 'a', 'button', 'li', 'small']) {
    const el = [...document.querySelectorAll(sel)].find(e => vis(e) && e.innerText.trim());
    if (el) { const s = getComputedStyle(el);
      typo[sel] = { family: s.fontFamily, size: s.fontSize, weight: s.fontWeight, line_height: s.lineHeight,
                    letter_spacing: s.letterSpacing, transform: s.textTransform, text: el.innerText.trim().slice(0, 80) }; }
  }
  const anims = document.getAnimations().slice(0, 400).map(a => {
    const t = a.effect && a.effect.getTiming ? a.effect.getTiming() : {}, tg = a.effect && a.effect.target;
    let kf = [];
    try { kf = a.effect.getKeyframes().map(k => Object.keys(k).filter(p => !['offset', 'easing', 'composite', 'computedOffset'].includes(p))).flat(); } catch (e) {}
    return { type: a.constructor.name, name: a.animationName || a.transitionProperty || a.id || '',
             duration: t.duration, delay: t.delay, easing: t.easing, iterations: t.iterations,
             properties: [...new Set(kf)].slice(0, 8),
             target: tg && tg.tagName ? tg.tagName.toLowerCase() + (typeof tg.className === 'string' && tg.className.trim()
                       ? '.' + tg.className.trim().split(/\s+/).slice(0, 2).join('.') : '') : null };
  });
  const keyframes = [];
  for (const sh of document.styleSheets) { try { for (const r of sh.cssRules) if (r.type === 7)
    keyframes.push({ name: r.name, css: r.cssText.slice(0, 500) }); } catch (e) {} }
  const g = window, libs = {};
  const probes = {
    gsap: () => g.gsap && g.gsap.version, ScrollTrigger: () => g.ScrollTrigger && 'yes',
    lottie: () => (g.lottie || g.bodymovin) && ((g.lottie || g.bodymovin).version || 'yes'),
    'lottie-player': () => document.querySelector('lottie-player,dotlottie-player,dotlottie-wc') && 'yes',
    three: () => g.THREE && g.THREE.REVISION, anime: () => g.anime && (g.anime.version || 'yes'),
    lenis: () => (g.Lenis || g.lenis) && 'yes', locomotive: () => g.LocomotiveScroll && 'yes',
    swiper: () => (g.Swiper || document.querySelector('.swiper')) && 'yes', splide: () => g.Splide && 'yes',
    rive: () => (g.rive || document.querySelector('canvas[class*=rive]')) && 'yes', pixi: () => g.PIXI && g.PIXI.VERSION,
    barba: () => g.barba && 'yes', splitting: () => g.Splitting && 'yes', aos: () => (g.AOS || document.querySelector('[data-aos]')) && 'yes',
    jquery: () => g.jQuery && g.jQuery.fn && g.jQuery.fn.jquery,
    react: () => (g.React && g.React.version) || (document.querySelector('#__next,[data-reactroot]') && 'likely'),
    next: () => (g.__NEXT_DATA__ || document.querySelector('script[src*="/_next/"]')) && 'yes',
    vue: () => (g.Vue && g.Vue.version) || (document.querySelector('[data-v-app]') && 'likely'),
    nuxt: () => g.__NUXT__ && 'yes', svelte: () => document.querySelector('[class*="svelte-"]') && 'likely',
    webflow: () => (g.Webflow || document.documentElement.dataset.wfPage) && 'yes',
    framer: () => document.querySelector('[data-framer-name],[data-framer-component-type]') && 'yes',
    shopify: () => g.Shopify && 'yes', wordpress: () => document.querySelector('link[href*="wp-content"],script[src*="wp-content"]') && 'yes',
    tailwind: () => document.querySelector('[class*="tw-"],[class~="flex"][class*="px-"]') && 'likely',
  };
  for (const [k, f] of Object.entries(probes)) { try { const v = f(); if (v) libs[k] = String(v); } catch (e) {} }
  const resources = performance.getEntriesByType('resource').map(e => ({ url: e.name, type: e.initiatorType,
    bytes: e.transferSize || e.encodedBodySize || 0 }));
  const loaded = [...document.fonts].filter(f => f.status === 'loaded').map(f => `${f.family.replace(/["']/g, '')}|${f.weight}|${f.style}`);
  const media = {};
  for (const e of document.querySelectorAll('video,canvas,svg,img,lottie-player,dotlottie-player,iframe')) if (vis(e)) add(media, e.tagName.toLowerCase(), 1);
  const videos = [...document.querySelectorAll('video')].map(v => v.currentSrc || v.src || (v.querySelector('source') || {}).src).filter(Boolean);
  return { title: document.title, url: location.href, viewport: [innerWidth, innerHeight],
           page_height: document.documentElement.scrollHeight, colors, bgs, fonts, typo, animations: anims,
           keyframes: keyframes.slice(0, 100), transitions, libraries: libs, resources,
           loaded_fonts: [...new Set(loaded)], media, videos: [...new Set(videos)] };
}"""


MOTION_JS = r"""() => {
  const g = window, out = { tweens: [], scroll_triggers: [], anime: [] };
  const skip = new Set(['ease','duration','delay','repeat','yoyo','stagger','onComplete','onUpdate','onStart','onRepeat',
    'onReverseComplete','scrollTrigger','overwrite','immediateRender','paused','id','data','callbackScope','runBackwards',
    'startAt','parent','lazy','inherit','repeatDelay','yoyoEase','keyframes','reversed','smoothChildTiming','autoRemoveChildren']);
  const desc = el => !el || !el.tagName ? (el && el.constructor ? el.constructor.name : null)
    : el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (typeof el.className === 'string' && el.className.trim()
      ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
  if (g.gsap && g.gsap.globalTimeline) {
    for (const t of g.gsap.globalTimeline.getChildren(true, true, false).slice(0, 400)) {
      const v = t.vars || {}, targets = t.targets ? t.targets() : [];
      out.tweens.push({ duration: +t.duration().toFixed(3), delay: +(t.delay() || 0).toFixed(3),
        ease: typeof v.ease === 'string' ? v.ease : (v.ease ? 'custom' : 'power1.out (default)'),
        repeat: v.repeat || 0, yoyo: !!v.yoyo, stagger: v.stagger != null ? JSON.stringify(v.stagger).slice(0, 60) : null,
        scroll: !!(v.scrollTrigger || t.scrollTrigger), props: Object.keys(v).filter(k => !skip.has(k)).slice(0, 10),
        targets: targets.length, target: desc(targets[0]) });
    }
  }
  if (g.ScrollTrigger && g.ScrollTrigger.getAll) {
    for (const st of g.ScrollTrigger.getAll().slice(0, 200)) {
      const v = st.vars || {};
      out.scroll_triggers.push({ trigger: desc(st.trigger), start: String(v.start ?? 'top bottom'), end: String(v.end ?? 'bottom top'),
        scrub: v.scrub ?? false, pin: !!v.pin, snap: !!v.snap, toggleActions: v.toggleActions || null });
    }
  }
  if (g.anime && g.anime.running) {
    for (const a of g.anime.running.slice(0, 200))
      out.anime.push({ duration: a.duration, delay: a.delay, easing: String(a.easing || (a.animations && a.animations[0] && a.animations[0].tweens && a.animations[0].tweens[0] && a.animations[0].tweens[0].easing) || ''), loop: a.loop, direction: a.direction,
        props: [...new Set((a.animations || []).map(x => x.property))].slice(0, 8) });
  }
  return out;
}"""


def _merge_motion(a, b):
    out = {}
    for k in ("tweens", "scroll_triggers", "anime"):
        seen, rows = set(), []
        for r in (a.get(k) or []) + (b.get(k) or []):
            key = json.dumps(r, sort_keys=True)
            if key not in seen:
                seen.add(key)
                rows.append(r)
        out[k] = rows
    return out


def _rgb(s):
    m = re.match(r"rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?", s or "")
    if not m or (m.group(4) is not None and float(m.group(4)) < 0.5):
        return None
    return tuple(int(float(m.group(i))) for i in (1, 2, 3))


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


def _lum(rgb):
    return sum(c * w for c, w in zip(rgb, (0.2126, 0.7152, 0.0722))) / 255


def _sat(rgb):
    return colorsys.rgb_to_hls(*(c / 255 for c in rgb))[2]


def palette(d):
    """ink / paper / accent / muted from what the page actually paints, weighted by area and text."""
    def ranked(m):
        out = {}
        for k, w in m.items():
            c = _rgb(k)
            if c:
                out[c] = out.get(c, 0) + w
        return sorted(out, key=out.get, reverse=True)
    bgs, txt = ranked(d["bgs"]), ranked(d["colors"])
    paper = bgs[0] if bgs else (255, 255, 255)
    ink = next((c for c in txt if abs(_lum(c) - _lum(paper)) > 0.4), txt[0] if txt else (20, 20, 20))
    pool = [c for c in bgs[:12] + txt[:12] if c not in (paper, ink)]
    accent = next((c for c in pool if _sat(c) > 0.35 and 0.15 < _lum(c) < 0.85), pool[0] if pool else ink)
    muted = next((c for c in txt if c not in (ink, accent) and abs(_lum(c) - _lum(paper)) > 0.2),
                 tuple((a + b) // 2 for a, b in zip(ink, paper)))
    swatches = [_hex(c) for c in (bgs[:6] + txt[:6])]
    return {"ink": _hex(ink), "paper": _hex(paper), "accent": _hex(accent), "muted": _hex(muted)}, \
        list(dict.fromkeys(swatches))


def _family(css):
    return (css or "").split(",")[0].strip().strip("\"'")


def _bundled_for(css_family, role):
    """The bundled contentkit face that plays the same role, when the site's own font isn't installed."""
    from .fonts import BUNDLED
    fam = _family(css_family)
    if fam.lower() in BUNDLED:
        return fam
    low = (css_family or "").lower()
    if "mono" in low:
        return "IBM Plex Mono"
    if "serif" in low and "sans" not in low:
        return "Instrument Serif"
    if any(w in low for w in ("condensed", "compressed", "narrow", "anton", "bebas", "oswald")):
        return "Anton"
    return "Inter Display:black" if role == "heavy" else "Inter"


def brand_draft(d, colors):
    t = d.get("typo", {})
    head = t.get("h1") or t.get("h2") or {}
    body = t.get("p") or t.get("li") or t.get("a") or {}
    lines = [f"# Brand draft reverse-engineered from {d['url']}",
             "# Colours are what the page paints most; fonts fall back to bundled faces when the",
             "# site's own aren't installed (install them, or license them, to use the originals).",
             f"name: \"{(d.get('title') or 'Untitled').split('|')[0].split(' - ')[0].strip()[:40]}\"",
             "colors: {" + ", ".join(f'{k}: "{v}"' for k, v in colors.items()) + "}",
             "type:",
             f"  display: \"{_bundled_for(head.get('family'), 'display')}\"    # site: {_family(head.get('family'))} {head.get('weight', '')} {head.get('size', '')}",
             f"  heavy: \"{_bundled_for(head.get('family'), 'heavy')}\"",
             f"  text: \"{_bundled_for(body.get('family'), 'text')}\"    # site: {_family(body.get('family'))} {body.get('size', '')}",
             "  mono: \"IBM Plex Mono\"", ""]
    return "\n".join(lines)


def _ffmpeg():
    if shutil.which("ffmpeg"):
        return shutil.which("ffmpeg")
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _scroll_video(page, out, seconds=8, fps=12):
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return None
    tmp = Path(tempfile.mkdtemp(prefix="rea-scroll-"))
    try:
        total = page.evaluate("document.documentElement.scrollHeight - innerHeight")
        frames = int(seconds * fps)
        for i in range(frames):
            page.evaluate(f"window.scrollTo(0, {max(total, 0) * i / max(frames - 1, 1)})")
            page.wait_for_timeout(int(1000 / fps) // 2)
            page.screenshot(path=str(tmp / f"{i:04d}.jpg"), type="jpeg", quality=85)
        page.evaluate("window.scrollTo(0, 0)")
        target = out / "scroll.mp4"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(tmp / "%04d.jpg"),
                        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-crf", "20", str(target)], check=True)
        return target
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def capture(endpoint, out, log=print):
    """Connect to REA's Chrome over CDP and write page.png, design.json, scroll.mp4, brand.draft.yaml."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log("design capture skipped: pip install playwright")
        return None
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(endpoint)
        page = next(p for c in b.contexts for p in c.pages if p.url.startswith("http"))
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(1500)
        d = page.evaluate(DESIGN_JS)            # animations first: scrolling changes what runs
        motion = page.evaluate(MOTION_JS)       # GSAP drops finished tweens: sample now and after scrolling
        try:
            page.screenshot(path=str(out / "page.png"), full_page=True)
        except Exception as e:
            log(f"no screenshot: {str(e).splitlines()[0][:120]}")
        try:
            v = _scroll_video(page, out)
            d["scroll_video"] = str(v) if v else None
        except Exception as e:
            log(f"no scroll video: {str(e).splitlines()[0][:120]}")
        # scroll-triggered animations only exist after scrolling: count them too
        d["animations_after_scroll"] = page.evaluate("document.getAnimations().length")
        d["motion"] = _merge_motion(motion, page.evaluate(MOTION_JS))
    colors, swatches = palette(d)
    d["palette"], d["swatches"] = colors, swatches
    (out / "design.json").write_text(json.dumps(d, indent=2))
    (out / "brand.draft.yaml").write_text(brand_draft(d, colors))
    return d

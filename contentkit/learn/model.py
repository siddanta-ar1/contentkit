"""Train: priors per format, a quality ranker, a nearest-reference index and discovered formats.
numpy only, so it runs on the Mac's contentkit venv without scikit-learn or torch."""
import json
import math
import time
from collections import Counter, defaultdict

import numpy as np

from . import data, root
from .features import KEYS, item_path, vector

PCTS = (10, 25, 50, 75, 90)


def load(kind=None):
    """Rows with features: (rows, {kind: X matrix}) aligned per kind."""
    rows = []
    for r in data.manifest():
        p = item_path(r["id"])
        if (kind is None or r["kind"] == kind) and p.exists():
            r = dict(r)
            r["feat"] = json.loads(p.read_text())
            rows.append(r)
    return rows


# --- targets ----------------------------------------------------------------------------

def targets(rows):
    """Soft quality target y in [0, 1] and a weight per row.
    A human verdict wins (weight 5). Otherwise blend the collection tier with engagement percentile
    inside (platform, metric kind), so a 10M-view channel doesn't drown a 40-like gem by itself."""
    lab = data.labels()
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        if r.get("metric"):
            groups[(r.get("platform"), r.get("metric_kind"))].append(i)
    pct = {}
    for idx in groups.values():
        vals = np.log1p([rows[i]["metric"] for i in idx])
        order = vals.argsort().argsort()
        for j, i in enumerate(idx):
            pct[i] = order[j] / max(len(idx) - 1, 1)
    y, w = np.zeros(len(rows)), np.zeros(len(rows))
    for i, r in enumerate(rows):
        v = lab.get(r["id"])
        if v:
            y[i], w[i] = (1.0 if v["verdict"] == "good" else 0.0), 5.0
            continue
        t = data.TIER_TARGET.get(r.get("tier"), 0.5)
        y[i] = 0.5 * t + 0.5 * pct[i] if i in pct else t
        w[i] = 1.0 if i in pct else 0.5
    return y, w


# --- scaling ----------------------------------------------------------------------------

class Scaler:
    """Median impute + robust scale (median / IQR), clipped: one odd video can't dominate."""

    def fit(self, X):
        self.med = np.nanmedian(X, 0)
        self.med = np.where(np.isnan(self.med), 0, self.med)
        q1, q3 = np.nanpercentile(X, 25, 0), np.nanpercentile(X, 75, 0)
        iqr = np.where(np.isnan(q3 - q1), 0, q3 - q1)
        sd = np.nanstd(X, 0)
        self.scale = np.where(iqr > 1e-9, iqr / 1.349, np.where(sd > 1e-9, sd, 1.0))
        return self

    def __call__(self, X):
        X = np.where(np.isnan(X), self.med, X)
        return np.clip((X - self.med) / self.scale, -5, 5)

    def dump(self):
        return {"med": self.med.tolist(), "scale": self.scale.tolist()}

    @classmethod
    def from_dict(cls, d):
        s = cls()
        s.med, s.scale = np.array(d["med"]), np.array(d["scale"])
        return s


# --- the ranker -------------------------------------------------------------------------

def fit_logistic(Z, y, w, l2=1.0, iters=3000, lr=0.2):
    """Weighted logistic regression on soft targets, plain gradient descent with L2."""
    n, d = Z.shape
    Zb = np.hstack([Z, np.ones((n, 1))])
    beta = np.zeros(d + 1)
    ws = w / w.sum()
    for _ in range(iters):
        p = 1 / (1 + np.exp(-Zb @ beta))
        g = Zb.T @ ((p - y) * ws) + l2 / n * np.r_[beta[:-1], 0]
        beta -= lr * g
    return beta


def predict(beta, Z):
    return 1 / (1 + np.exp(-(np.hstack([Z, np.ones((len(Z), 1))]) @ beta)))


def auc(score, truth):
    pos, neg = score[truth], score[~truth]
    if not len(pos) or not len(neg):
        return math.nan
    ranks = np.concatenate([pos, neg]).argsort().argsort() + 1
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


# --- formats ----------------------------------------------------------------------------

def kmeans(Z, k, iters=40, seed=0):
    rng = np.random.default_rng(seed)
    c = Z[[rng.integers(len(Z))]]
    for _ in range(1, k):  # k-means++ seeding
        d = ((Z[:, None] - c[None]) ** 2).sum(-1).min(1)
        c = np.vstack([c, Z[rng.choice(len(Z), p=d / d.sum())]]) if d.sum() else np.vstack([c, Z[rng.integers(len(Z))]])
    for _ in range(iters):
        lab = ((Z[:, None] - c[None]) ** 2).sum(-1).argmin(1)
        c = np.array([Z[lab == j].mean(0) if (lab == j).any() else c[j] for j in range(k)])
    return lab, c


def _describe(center, keys, top=4):
    order = np.argsort(-np.abs(center))[:top]
    return ", ".join(f"{'more' if center[i] > 0 else 'less'} {keys[i]}" for i in order if abs(center[i]) > 0.5) or "average"


# --- train ------------------------------------------------------------------------------

def train(log=print, min_group=8):
    out = root() / "model"
    out.mkdir(parents=True, exist_ok=True)
    rows = load()
    if not rows:
        raise SystemExit("nothing measured yet: run `contentkit learn ingest` and `contentkit learn features` first")
    priors, rankers, formats, index = {}, {}, {}, {}
    for kind in ("video", "poster"):
        R = [r for r in rows if r["kind"] == kind]
        if len(R) < 5:
            continue
        keys = KEYS[kind]
        X = np.array([vector(r["feat"], kind) for r in R])
        sc = Scaler().fit(X)
        Z = sc(X)

        # priors: overall + per format with enough examples, from the better half when we know quality
        y, w = targets(R)
        good = y >= np.median(y)
        groups = defaultdict(list)
        for i, r in enumerate(R):
            groups["*"].append(i)
            groups[r.get("format") or "unsorted"].append(i)
        priors[kind] = {}
        for g, idx in groups.items():
            if len(idx) < min_group:
                continue
            sel = [i for i in idx if good[i]] if sum(good[i] for i in idx) >= min_group else idx
            P = np.nanpercentile(X[sel], PCTS, 0)
            priors[kind][g] = {"n": len(sel), **{k: [None if math.isnan(v) else round(float(v), 4) for v in P[:, j]]
                                                  for j, k in enumerate(keys)},
                               "palette": Counter(c for i in sel for c, _ in R[i]["feat"].get("palette", [])[:2]).most_common(6)}

        beta = fit_logistic(Z, y, w)
        rankers[kind] = {"keys": keys, "scaler": sc.dump(), "beta": beta.tolist(), "n": len(R),
                         "weights": sorted(zip(keys, np.round(beta[:-1], 3).tolist()), key=lambda t: -abs(t[1]))[:12]}

        k = int(min(24, max(2, round(math.sqrt(len(R) / 2)))))
        lab, cents = kmeans(Z, k)
        formats[kind] = []
        for j in range(k):
            idx = np.where(lab == j)[0]
            if not len(idx):
                continue
            pool = idx[y[idx] >= 0.5] if (y[idx] >= 0.5).any() else idx   # exemplars: never a known-bad item
            near = pool[np.argsort(((Z[pool] - cents[j]) ** 2).sum(1))[:5]]
            formats[kind].append({"cluster": j, "size": int(len(idx)), "looks_like": _describe(cents[j], keys),
                                  "labels": Counter(R[i].get("format") for i in idx).most_common(3),
                                  "mean_quality": round(float(y[idx].mean()), 3),
                                  "exemplars": [R[i].get("url") or R[i].get("path") for i in near]})
        formats[kind].sort(key=lambda f: -f["mean_quality"])
        index[kind] = (np.array([r["id"] for r in R]), Z.astype(np.float32), np.array([r.get("format", "") for r in R]))
        log(f"{kind}: {len(R)} items, {len(priors[kind])} prior groups, {k} formats found")

    (out / "priors.json").write_text(json.dumps(priors, indent=1))
    (out / "ranker.json").write_text(json.dumps(rankers, indent=1))
    (out / "formats.json").write_text(json.dumps(formats, indent=1, ensure_ascii=False))
    np.savez_compressed(out / "index.npz", **{f"{k}_{n}": a for k, (ids, Z, fm) in index.items()
                                              for n, a in (("ids", ids), ("Z", Z), ("fmt", fm))})
    meta = {"trained": time.strftime("%Y-%m-%d %H:%M"), "items": len(rows), "labels": len(data.labels())}
    (out / "meta.json").write_text(json.dumps(meta))
    log(f"model saved in {out}")
    return meta


def load_model():
    d = root() / "model"
    if not (d / "ranker.json").exists():
        return None
    m = {n: json.loads((d / f"{n}.json").read_text()) for n in ("priors", "ranker", "formats", "meta")}
    npz = np.load(d / "index.npz", allow_pickle=False)
    m["index"] = {k: (npz[f"{k}_ids"], npz[f"{k}_Z"], npz[f"{k}_fmt"]) for k in ("video", "poster") if f"{k}_ids" in npz}
    return m


# --- evaluation -------------------------------------------------------------------------

def evaluate(folds=5, log=print):
    """Cross-validated: does the ranker separate good from bad, and does the nearest-neighbour vote
    recognise an item's format? Written to model/report.md."""
    lines = ["# learn: evaluation", ""]
    for kind in ("video", "poster"):
        R = load(kind)
        if len(R) < 20:
            lines.append(f"- {kind}: {len(R)} items, too few to evaluate (need 20)")
            continue
        X = np.array([vector(r["feat"], kind) for r in R])
        y, w = targets(R)
        lab = data.labels()
        human = np.array([r["id"] in lab for r in R])
        truth = y >= 0.5
        rng = np.random.default_rng(0)
        fold = rng.integers(folds, size=len(R))
        pred = np.zeros(len(R))
        fmt_hit = []
        fm = np.array([r.get("format") or "" for r in R])
        for f in range(folds):
            tr, te = fold != f, fold == f
            sc = Scaler().fit(X[tr])
            beta = fit_logistic(sc(X[tr]), y[tr], w[tr], iters=1500)
            pred[te] = predict(beta, sc(X[te]))
            Ztr, Zte = sc(X[tr]), sc(X[te])
            for zi, true_f in zip(Zte, fm[te]):
                nn = np.argsort(((Ztr - zi) ** 2).sum(1))[:7]
                fmt_hit.append(Counter(fm[tr][nn]).most_common(1)[0][0] == true_f)
        top = pred >= np.percentile(pred, 90)
        lines += [f"## {kind} ({len(R)} items, {int(human.sum())} with a human verdict)",
                  f"- ranker AUC, all targets: {auc(pred, truth):.3f}",
                  f"- ranker AUC, human verdicts only: {auc(pred[human], truth[human]):.3f}" if human.sum() >= 10 and len(set(truth[human])) > 1
                  else "- ranker AUC, human verdicts only: need 10+ verdicts with both good and bad",
                  f"- share of 'good' in the top 10% by score: {truth[top].mean():.0%} (base rate {truth.mean():.0%})",
                  f"- format recognised by 7 nearest neighbours: {np.mean(fmt_hit):.0%} "
                  f"(chance ≈ {max(Counter(fm).values()) / len(fm):.0%})", ""]
    (root() / "model").mkdir(parents=True, exist_ok=True)
    (root() / "model" / "report.md").write_text("\n".join(lines))
    log("\n".join(lines))
    return lines

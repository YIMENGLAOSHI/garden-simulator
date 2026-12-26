#!/usr/bin/env python3
"""SIM-002 add-on: rank candidate model classes by marginal likelihood (Laplace approximation).

residual_attribution.py answers "how much of the error is not a parameter problem". It cannot answer
"then which structural problem is it" - that needs more than one structural hypothesis to compare.

    log Z_k ~= log p(y|theta_hat_k) - (p/2)log n + (p/2)log 2pi - 0.5log|X'X| + p log sigma

Marginal likelihood rather than RSS: a more complex candidate always fits better in sample, so RSS
always picks the most complex one. The p log n and log|X'X| terms are the price of that complexity.

A gap below decision_threshold (default 1.0, top of the Jeffreys "barely worth mentioning" band) means
the data do not separate the candidates, and the honest output is "indeterminate", not a winner.

The candidate list is part of the answer: log Z ranks only within the set given. If the true structure
is not in the set, the comparison still names a best candidate, and that name is wrong.

Candidates whose design is near-collinear (cond(X'X) > 1e10) are reported as log_evidence=null and
excluded, never ranked: the -0.5log|X'X| volume term then dominates, and a column scaled at 1e-6
against the intercept yields delta_logZ near 9 with an identical fit. --center mean-centres columns
(same column space, better conditioning) and the report says basis=centered.

    python engine/model_class_compare.py --input cmp.json --out result.json

Input: {"y": [...], "decision_threshold": 1.0, "center_columns": false,
        "candidates": [{"id": "rigid", "X": [[0.0], ...]},
                       {"id": "bilinear", "y_pred": [...], "n_params": 3}]}

Pure standard library. See protocols/residual_attribution.md section 7.
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from residual_attribution import ols  # noqa: E402  single source of truth for OLS

SMALL_N = 10      # below this the Laplace/BIC approximation misranks close candidates
ILL_COND = 1e10   # above this cond(X'X) the volume term dominates the score


def _det(a):
    """Determinant by Gaussian elimination with partial pivoting. 0.0 if singular."""
    n = len(a)
    m = [row[:] for row in a]
    det = 1.0
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            return 0.0
        if piv != col:
            m[col], m[piv] = m[piv], m[col]
            det = -det
        det *= m[col][col]
        pv = m[col][col]
        for r in range(col + 1, n):
            f = m[r][col] / pv
            if f:
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return det


def _xtx(X):
    design = [[1.0] + list(r) for r in X]
    n, p = len(design), len(design[0])
    return [[sum(design[k][i] * design[k][j] for k in range(n)) for j in range(p)]
            for i in range(p)], p


def _eigvals_sym(a):
    """Eigenvalues of a symmetric matrix by cyclic Jacobi rotations."""
    n = len(a)
    m = [row[:] for row in a]
    for _ in range(100):
        off = sum(m[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
        if off < 1e-30:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                if abs(m[p][q]) < 1e-300:
                    continue
                theta = (m[q][q] - m[p][p]) / (2.0 * m[p][q])
                t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                for k in range(n):
                    mkp, mkq = m[k][p], m[k][q]
                    m[k][p] = c * mkp - s * mkq
                    m[k][q] = s * mkp + c * mkq
                for k in range(n):
                    mpk, mqk = m[p][k], m[q][k]
                    m[p][k] = c * mpk - s * mqk
                    m[q][k] = s * mpk + c * mqk
    return [m[i][i] for i in range(n)]


def _cond_xtx(xtx):
    ev = _eigvals_sym(xtx)
    lo, hi = min(ev), max(ev)
    return float("inf") if lo <= 0.0 else hi / lo


def _center(X):
    """Mean-centre columns. Column space unchanged (intercept present), so RSS is identical."""
    if not X:
        return X
    p, n = len(X[0]), len(X)
    means = [sum(row[j] for row in X) / float(n) for j in range(p)]
    return [[row[j] - means[j] for j in range(p)] for row in X]


def evidence_from_design(y, X):
    """Laplace marginal likelihood for a candidate given its design matrix."""
    n = len(y)
    fit, r2 = ols(X, y)
    rss = sum((a - b) ** 2 for a, b in zip(y, fit))
    xtx, p = _xtx(X)
    d = abs(_det(xtx))
    logdet = math.log(d) if d > 0 else None
    cond = _cond_xtx(xtx)
    sigma2 = max(rss / float(n), 1e-300)
    loglik = -0.5 * n * (math.log(2.0 * math.pi * sigma2) + 1.0)
    out = {"form": "laplace", "rss": rss, "r2": r2, "n_params": p, "sigma2": sigma2,
           "log_likelihood": loglik, "logdet_xtx": logdet,
           "condition_number": (None if math.isinf(cond) else cond), "degenerate": None,
           "log_evidence": None}
    if logdet is None:
        out["degenerate"] = "X'X singular (collinear columns); evidence undefined"
        return out
    if cond > ILL_COND:
        out["degenerate"] = ("design near-singular (cond(X'X)=%.3g > %.0e); the Laplace volume "
                             "term dominates and the evidence value is not usable" % (cond, ILL_COND))
        return out
    out["log_evidence"] = (loglik - 0.5 * p * math.log(n) + 0.5 * p * math.log(2.0 * math.pi)
                           - 0.5 * logdet + 0.5 * p * math.log(sigma2))
    return out


def evidence_from_pred(y, y_pred, n_params):
    """BIC-form evidence for a candidate that only supplies a point prediction."""
    n = len(y)
    if len(y_pred) != n:
        raise ValueError("y_pred length %d != len(y) %d" % (len(y_pred), n))
    if n_params is None:
        raise ValueError("candidate supplies y_pred but no n_params; refusing to guess the "
                         "complexity penalty, because the penalty decides the ranking")
    p = int(n_params)
    if p < 1:
        raise ValueError("n_params must be >= 1 (intercept counts)")
    rss = sum((a - b) ** 2 for a, b in zip(y, y_pred))
    sigma2 = max(rss / float(n), 1e-300)
    loglik = -0.5 * n * (math.log(2.0 * math.pi * sigma2) + 1.0)
    return {"form": "bic", "rss": rss, "n_params": p, "sigma2": sigma2, "log_likelihood": loglik,
            "logdet_xtx": None, "condition_number": None, "degenerate": None,
            "log_evidence": loglik - 0.5 * p * math.log(n) + 0.5 * p * math.log(2.0 * math.pi)}


def compare(y, candidates, threshold=1.0, center=False):
    """Rank candidate model classes on the evidence scale and decide whether the data decide."""
    n = len(y)
    if not candidates:
        return {"protocol": "SIM-002", "verdict": "no_candidates", "error": "no_candidates",
                "reason": "no candidate model classes supplied; nothing to compare"}

    rows, problems, forms = [], [], set()
    for i, c in enumerate(candidates):
        cid = str(c.get("id") or ("cand%d" % (i + 1)))
        try:
            if c.get("X") is not None:
                X = c["X"]
                if len(X) != n:
                    raise ValueError("X has %d rows but y has %d" % (len(X), n))
                ev = evidence_from_design(y, _center(X) if center else X)
            elif c.get("y_pred") is not None:
                ev = evidence_from_pred(y, c["y_pred"], c.get("n_params"))
            else:
                raise ValueError("candidate needs either X or y_pred")
        except ValueError as e:
            problems.append({"id": cid, "error": str(e)})
            continue
        ev.update({"id": cid, "note": c.get("note")})
        forms.add(ev["form"])
        rows.append(ev)

    usable = [r for r in rows if r["log_evidence"] is not None]
    for r in rows:
        if r["log_evidence"] is None:
            problems.append({"id": r["id"], "error": r["degenerate"]})

    out = {"protocol": "SIM-002", "n_obs": n, "decision_threshold": threshold,
           "basis": "centered" if center else "raw", "forms_used": sorted(forms),
           "candidates": [{"id": r["id"], "form": r["form"], "n_params": r["n_params"],
                           "rss": r["rss"], "r2": r.get("r2"),
                           "condition_number": (None if r.get("condition_number") is None
                                                else round(r["condition_number"], 3)),
                           "log_evidence": (None if r["log_evidence"] is None
                                            else round(r["log_evidence"], 4)),
                           "note": r["note"]} for r in rows],
           "problems": problems, "flags": []}

    excluded = [r["id"] for r in rows if r["log_evidence"] is None]
    if excluded:
        out["flags"].append("%d candidate(s) excluded as degenerate (%s); a raw polynomial basis often "
                            "trips this - center or orthogonalise the columns, then compare again"
                            % (len(excluded), ", ".join(excluded)))

    if len(forms) > 1:
        out.update({"verdict": "incomparable", "best": None, "second": None, "delta": None,
                    "resolved": False,
                    "reason": "candidates mix evidence forms %s; the volume term log|X'X| exists in "
                              "laplace but not in bic, so the gaps are not on one scale"
                              % sorted(forms)})
        return out

    if len(usable) < 2:
        out.update({"verdict": "insufficient_candidates",
                    "best": (usable[0]["id"] if usable else None), "second": None,
                    "delta": None, "resolved": False,
                    "reason": "%d candidate(s) produced a usable evidence value; comparison needs 2"
                              % len(usable)})
        return out

    usable.sort(key=lambda r: -r["log_evidence"])
    best, second = usable[0], usable[1]
    delta = best["log_evidence"] - second["log_evidence"]

    top = usable[0]["log_evidence"]
    exps = [math.exp(r["log_evidence"] - top) for r in usable]
    tot = sum(exps)
    for r, e in zip(usable, exps):
        r["weight"] = e / tot

    resolved = delta >= threshold
    out.update({
        "best": best["id"], "second": second["id"], "delta": round(delta, 4), "resolved": resolved,
        "weights": {r["id"]: round(r.get("weight", 0.0), 4) for r in usable},
        "verdict": "resolved" if resolved else "indeterminate",
        "reason": ("%s leads %s by delta_logZ=%.3f >= threshold %.3f"
                   % (best["id"], second["id"], delta, threshold) if resolved else
                   "%s and %s differ by delta_logZ=%.3f < threshold %.3f: these data do not "
                   "distinguish them; report both, do not name a structural cause"
                   % (best["id"], second["id"], delta, threshold)),
        "candidate_set": [r["id"] for r in usable],
        "scope_note": "ranking is conditional on the candidate set listed above; if the true "
                      "structure is not in the set, the winner is still wrong",
    })

    if n < SMALL_N:
        out["flags"].append("n=%d < %d: the Laplace/BIC approximation can misrank close candidates"
                            % (n, SMALL_N))
    if len(usable) >= 3:
        out["flags"].append("best selected among %d candidates: delta is not corrected for multiple "
                            "comparison; more candidates means more ways to over-declare a winner"
                            % len(usable))
    if not resolved:
        out["flags"].append("indeterminate: do not convert this comparison into a structural claim")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--decision-threshold", type=float, default=None,
                    help="delta_logZ needed to name a winner (default 1.0, or the input's value)")
    ap.add_argument("--center", action="store_true",
                    help="mean-centre design columns before scoring (reported as basis=centered)")
    args = ap.parse_args()

    with open(args.input, encoding="utf-8") as f:
        d = json.load(f)
    y = d["y"]
    thr = (args.decision_threshold if args.decision_threshold is not None
           else d.get("decision_threshold", 1.0))
    center = args.center or bool(d.get("center_columns", False))
    res = compare(y, d.get("candidates") or [], thr, center)

    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("verdict") in ("resolved", "indeterminate") else 3


if __name__ == "__main__":
    sys.exit(main())
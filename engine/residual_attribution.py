#!/usr/bin/env python3
"""SIM-002 residual attribution.

Three-way decomposition of simulation residuals into
    model_form / parameter / state_drift (unexplained) ,
plus CUSUM changepoint detection on the unexplained channel.

If the input carries a "candidates" list, engine/model_class_compare.py ranks those candidate model
classes on the marginal-likelihood scale and reports whether these data separate them. That answers
"which structural problem is it", which the decomposition cannot: the decomposition can say how much
of the error is not a parameter problem, never which structure is more plausible. The comparison is
"indeterminate" when the top-two gap falls below the decision threshold, and it is always conditional
on the candidate list supplied.

Pure standard library (no numpy). Input/output JSON. See protocols/residual_attribution.md.

    python engine/residual_attribution.py --input in.json --out report.json
"""
import argparse
import json
import math
import sys


def _mean(v):
    return sum(v) / float(len(v)) if v else 0.0


def _var(v):
    if len(v) < 2:
        return 0.0
    m = _mean(v)
    return sum((x - m) ** 2 for x in v) / float(len(v) - 1)


def _inv(a):
    n = len(a)
    m = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            return None
        m[col], m[piv] = m[piv], m[col]
        pv = m[col][col]
        m[col] = [x / pv for x in m[col]]
        for r in range(n):
            if r != col and abs(m[r][col]) > 1e-15:
                f = m[r][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [row[n:] for row in m]


def ols(X, y):
    """Return fitted values and R^2. X: list[list[float]] without intercept."""
    n = len(y)
    design = [[1.0] + list(row) for row in X]
    p = len(design[0])
    xtx = [[sum(design[k][i] * design[k][j] for k in range(n)) for j in range(p)] for i in range(p)]
    xty = [sum(design[k][i] * y[k] for k in range(n)) for i in range(p)]
    inv = _inv(xtx)
    if inv is None:
        return [0.0] * n, 0.0
    beta = [sum(inv[i][j] * xty[j] for j in range(p)) for i in range(p)]
    fit = [sum(beta[i] * design[k][i] for i in range(p)) for k in range(n)]
    resid = [y[k] - fit[k] for k in range(n)]
    ss_tot = sum((v - _mean(y)) ** 2 for v in y)
    ss_res = sum(v * v for v in resid)
    r2 = 0.0 if ss_tot <= 0 else 1.0 - ss_res / ss_tot
    return fit, r2


def cusum(values, k_sigma=0.5, h_sigma=5.0):
    """Two-sided CUSUM changepoints. Returns list of indices where alarm fires."""
    if len(values) < 8:
        return []
    mu, sd = _mean(values), math.sqrt(max(_var(values), 1e-18))
    k, h = k_sigma * sd, h_sigma * sd
    sp = sn = 0.0
    out = []
    last = -999
    for i, v in enumerate(values):
        sp = max(0.0, sp + (v - mu) - k)
        sn = max(0.0, sn - (v - mu) - k)
        if (sp > h or sn > h) and i - last > 5:
            out.append(i)
            last = i
            sp = sn = 0.0
    return out


def decompose(resid, Xp, Xf):
    """Symmetric two-order variance decomposition."""
    total = _var(resid)
    fit_p, _ = ols(Xp, resid)
    r_after_p = [r - f for r, f in zip(resid, fit_p)]
    fit_f_of_p, _ = ols(Xf, r_after_p)
    r_after_pf = [r - f for r, f in zip(r_after_p, fit_f_of_p)]

    fit_f, _ = ols(Xf, resid)
    r_after_f = [r - f for r, f in zip(resid, fit_f)]
    fit_p_of_f, _ = ols(Xp, r_after_f)
    r_after_fp = [r - f for r, f in zip(r_after_f, fit_p_of_f)]

    share_param_a = total - _var(r_after_p)
    share_form_a = _var(r_after_p) - _var(r_after_pf)
    share_form_b = total - _var(r_after_f)
    share_param_b = _var(r_after_f) - _var(r_after_fp)

    share_param = max(0.0, 0.5 * (share_param_a + share_param_b))
    share_form = max(0.0, 0.5 * (share_form_a + share_form_b))
    unexplained_series = [(a + b) / 2.0 for a, b in zip(r_after_pf, r_after_fp)]
    share_drift = max(0.0, _var(unexplained_series))

    denom = max(total, 1e-18)
    return {
        "total_var": total,
        "model_form": share_form / denom,
        "parameter": share_param / denom,
        "state_drift": share_drift / denom,
        "unexplained_series": unexplained_series,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--drift-alert", type=float, default=0.20,
                    help="state_drift share above this is flagged (default 0.20)")
    ap.add_argument("--k", type=float, default=0.5)
    ap.add_argument("--h", type=float, default=5.0)
    args = ap.parse_args()

    with open(args.input, encoding="utf-8") as f:
        d = json.load(f)

    y_obs = d["y_obs"]
    y_model = d["y_model"]
    n = len(y_obs)
    if n != len(y_model):
        sys.stderr.write("y_obs / y_model length mismatch\n")
        return 3
    Xp = d.get("X_param") or [[0.0]] * n
    Xf = d.get("X_form") or [[0.0]] * n
    if len(Xp) != n or len(Xf) != n:
        sys.stderr.write("X_* row count must equal len(y_obs)\n")
        return 3

    resid = [o - m for o, m in zip(y_obs, y_model)]
    dec = decompose(resid, Xp, Xf)
    cps = cusum(dec["unexplained_series"], args.k, args.h)

    flags = []
    if dec["state_drift"] > args.drift_alert:
        flags.append("state_drift share %.2f > %.2f: possible real structure change, do NOT retune parameters"
                     % (dec["state_drift"], args.drift_alert))
    if dec["model_form"] > 0.5:
        flags.append("model_form dominant: retuning parameters cannot fix this; revise assumptions")
    if not flags:
        flags.append("no dominant variance channel")

    # Optional: rank candidate model classes. Imported inside main on purpose - model_class_compare
    # imports this module's ols, so a module-level import here would be circular.
    cc = None
    if d.get("candidates"):
        import os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from model_class_compare import compare as compare_candidates
        cc = compare_candidates(y_obs, d["candidates"], d.get("decision_threshold", 1.0),
                                bool(d.get("center_columns", False)))
        v = cc.get("verdict")
        if v == "resolved":
            flags.append("candidate comparison resolved: %s leads by delta_logZ=%.3f, conditional on "
                         "the %d candidate classes supplied"
                         % (cc["best"], cc["delta"], len(cc.get("candidate_set") or [])))
        elif v == "indeterminate":
            flags.append("candidate comparison indeterminate: top two differ by delta_logZ=%.3f < "
                         "threshold %.3f, so these data do not name a structural cause"
                         % (cc["delta"], cc["decision_threshold"]))
        else:
            flags.append("candidate comparison gave no verdict (%s); see candidate_comparison" % v)

    report = {
        "protocol": "SIM-002",
        "calibration_state": d.get("calibration_state", "unknown"),
        "out_of_domain": bool(d.get("out_of_domain", False)),
        "metric": {
            "rmse": math.sqrt(sum(r * r for r in resid) / float(n)),
            "resid_var": _var(resid),
        },
        "shares": {k: round(v, 4) for k, v in dec.items() if k != "unexplained_series"},
        "changepoints": {"indices": cps, "method": "cusum k=%.2f h=%.2f" % (args.k, args.h)},
        "flags": flags,
        "status": "supported" if d.get("calibration_state", "unknown") in ("normal", "damaged") else "unsupported",
        "status_reason": ("calibration_state declared" if d.get("calibration_state", "unknown") in ("normal", "damaged")
                          else "calibration_state must be declared (normal|damaged); absence makes attribution meaningless"),
    }

    if cc is not None:
        report["candidate_comparison"] = cc

    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

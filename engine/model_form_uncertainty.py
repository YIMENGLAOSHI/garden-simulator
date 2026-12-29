#!/usr/bin/env python3
"""SIM-002 G1: model-form uncertainty from a declared set of surrogate model forms.

Why this exists
---------------
A simulation result is "the model says X". When the closure / discretisation / basis
choice is itself a free parameter, the honest statement is "the model family says X to
within <envelope>". Two numbers that differ by less than that envelope are not evidence
of a difference; a claim that quotes one form's value as the answer is quoting a choice.

This tool does not decide what a tolerable envelope is. That number depends on the
quantity and on who is going to act on it, so it must be passed in as
`model_form_tolerance` with a `tolerance_basis`. There is no default. A missing
tolerance is a usage error, not a reason to pick one here.

States (exit 0 pass, 1 warnings, 2 blocker, 3 usage error)
----------------------------------------------------------
G1a  fewer than 2 model forms                            -> insufficient_forms (2)
G1b  `model_form_tolerance` missing / <= 0 / not numeric -> usage error (3)
G1c  a form has no predictions, or lengths disagree      -> usage error (3)
G1d  any prediction is nan/inf                           -> usage error (3)
G1e  envelope spread > tolerance                         -> model_form_dominant (2)
G1f  envelope spread <= tolerance                        -> parameter_dominant (0)
G1g  reference declared but outside the envelope         -> form_set_incomplete (2)
G1h  `tolerance_basis` blank                             -> warning (1)
G1i  relative spread undefined (mean ~ 0)                -> note only

Why "parameter_dominant" is not a pass on correctness
-----------------------------------------------------
It only says model-form choice moves the answer less than the declared tolerance. It
says nothing about whether any of the declared forms is right; G1g is the only check
here that can catch a form set that excludes the true behaviour, and it needs a
reference to do it.

Usage
-----
  python engine/model_form_uncertainty.py --spec protocols/model_form_uncertainty.example.json
  python engine/model_form_uncertainty.py --spec s.json --json
  python engine/model_form_uncertainty.py --self-test

Stdlib only, offline. Self-test is analytic: every expected number below is computed
from the fixture by hand, not produced by the tool.
"""
import argparse
import json
import math
import sys

VERSION = "v0.1.0"

EXIT_OK = 0
EXIT_WARN = 1
EXIT_BLOCK = 2
EXIT_USAGE = 3

REL_FLOOR = 1e-12  # 只用于判断相对量的分母是否实质为 0，不是精度阈值


class SpecError(Exception):
    """Input cannot be evaluated. Never downgraded to a warning."""


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return float(x)


def _series(obj, name):
    if not isinstance(obj, list) or not obj:
        raise SpecError("%s predictions must be a non-empty list" % name)
    out = []
    for i, v in enumerate(obj):
        f = _num(v)
        if f is None:
            raise SpecError("%s prediction[%d] is not a finite number: %r" % (name, i, v))
        out.append(f)
    return out


def load_spec(spec):
    """Validate a spec dict and return a normalised structure. Raises SpecError."""
    if not isinstance(spec, dict):
        raise SpecError("spec must be an object")

    forms = spec.get("model_forms")
    if not isinstance(forms, dict) or not forms:
        raise SpecError("model_forms must be a non-empty object mapping name -> {predictions: [...]}")

    norm = {}
    width = None
    for name, body in forms.items():
        if not isinstance(body, dict):
            raise SpecError("model_forms[%s] must be an object" % name)
        preds = _series(body.get("predictions"), name)
        if width is None:
            width = len(preds)
        elif len(preds) != width:
            raise SpecError("model_forms[%s] has %d predictions, expected %d"
                            % (name, len(preds), width))
        norm[name] = {"predictions": preds, "basis": body.get("basis") or ""}

    tol = _num(spec.get("model_form_tolerance"))
    if tol is None:
        raise SpecError("model_form_tolerance is required and must be a finite number: "
                        "this tool has no default, the tolerance belongs to the caller")
    if tol <= 0:
        raise SpecError("model_form_tolerance must be > 0, got %r" % spec.get("model_form_tolerance"))

    ref = spec.get("reference")
    ref_preds = None
    ref_source = None
    if ref is not None:
        if not isinstance(ref, dict):
            raise SpecError("reference must be an object with predictions and source")
        ref_preds = _series(ref.get("predictions"), "reference")
        if len(ref_preds) != width:
            raise SpecError("reference has %d predictions, expected %d" % (len(ref_preds), width))
        ref_source = ref.get("source") or ""

    return {
        "case_id": spec.get("case_id") or "<no-id>",
        "quantity": spec.get("quantity") or "",
        "unit": spec.get("unit") or "",
        "forms": norm,
        "tolerance": tol,
        "tolerance_basis": (spec.get("tolerance_basis") or "").strip(),
        "reference": ref_preds,
        "reference_source": ref_source,
        "n_points": width,
    }


def evaluate(spec):
    """Return {'state','spread','spread_rel','blockers','warns','notes',...} for a spec dict."""
    blockers, warns, notes = [], [], []
    try:
        s = load_spec(spec)
    except SpecError as e:
        return {"state": "invalid_spec", "exit": EXIT_USAGE, "spread": None, "spread_rel": None,
                "blockers": [str(e)], "warns": [], "notes": [], "case_id":
                    (spec.get("case_id") if isinstance(spec, dict) else None)}

    names = sorted(s["forms"])
    n = s["n_points"]
    if len(names) < 2:
        blockers.append("only %d model form declared (%s): model-form uncertainty cannot be "
                        "estimated from one form, the envelope would be identically zero"
                        % (len(names), names[0]))
        return {"state": "insufficient_forms", "exit": EXIT_BLOCK, "spread": None,
                "spread_rel": None, "blockers": blockers, "warns": warns, "notes": notes,
                "case_id": s["case_id"], "forms": names, "tolerance": s["tolerance"],
                "unit": s["unit"]}

    # 逐点包络：每个输入点上取各形式预测的最小/最大值
    lower, upper, width_at = [], [], []
    for i in range(n):
        vals = [s["forms"][m]["predictions"][i] for m in names]
        lo, hi = min(vals), max(vals)
        lower.append(lo)
        upper.append(hi)
        width_at.append(hi - lo)

    spread = max(width_at)
    i_max = width_at.index(spread)
    mean_abs = []
    for i in range(n):
        vals = [s["forms"][m]["predictions"][i] for m in names]
        mean_abs.append(sum(vals) / len(vals))
    denom = max(abs(v) for v in mean_abs) if mean_abs else 0.0
    if denom <= REL_FLOOR:
        spread_rel = None
        notes.append("relative spread undefined: mean prediction is ~0 in this unit, "
                     "only the absolute envelope is meaningful")
    else:
        spread_rel = spread / denom

    if s["tolerance_basis"] == "":
        warns.append("tolerance_basis blank: the tolerance is declared but not justified; "
                     "a number nobody owns will be renegotiated by whoever it inconveniences")

    if spread > s["tolerance"]:
        state, code = "model_form_dominant", EXIT_BLOCK
        blockers.append(
            "envelope spread %.6g %s at point %d exceeds declared tolerance %.6g: model-form "
            "choice moves the answer more than the tolerance allows, so a difference smaller "
            "than %.6g cannot be attributed to anything else" % (spread, s["unit"], i_max,
                                                                s["tolerance"], spread))
    else:
        state, code = "parameter_dominant", EXIT_OK
        notes.append("envelope spread %.6g <= tolerance %.6g at every point (max at point %d): "
                     "model-form choice is inside the declared budget"
                     % (spread, s["tolerance"], i_max))
        if abs(spread - s["tolerance"]) <= REL_FLOOR * max(1.0, s["tolerance"]):
            notes.append("spread equals the tolerance exactly: the verdict flips on the next "
                         "digit, treat as boundary rather than as margin")

    best_form = worst_form = None
    ref_check = None
    if s["reference"] is not None:
        errs = {}
        for m in names:
            errs[m] = max(abs(s["forms"][m]["predictions"][i] - s["reference"][i]) for i in range(n))
        best_form = min(errs, key=lambda k: (errs[k], k))
        worst_form = max(errs, key=lambda k: (errs[k], k))
        notes.append("max |form - reference|: %s" % ", ".join(
            "%s=%.6g" % (m, errs[m]) for m in sorted(errs)))
        outside = [i for i in range(n)
                   if s["reference"][i] < lower[i] - REL_FLOOR or s["reference"][i] > upper[i] + REL_FLOOR]
        ref_check = {"best_form": best_form, "worst_form": worst_form,
                     "errors": {m: errs[m] for m in sorted(errs)},
                     "covers_reference": not outside,
                     "outside_points": outside[:20]}
        if outside:
            blockers.append(
                "reference falls outside the envelope at %d of %d points (first: %d): the declared "
                "form set does not contain the true behaviour, so a small spread means the forms "
                "agree with each other, not with reality" % (len(outside), n, outside[0]))
            state, code = "form_set_incomplete", max(code, EXIT_BLOCK)

    return {
        "state": state, "exit": code, "case_id": s["case_id"], "quantity": s["quantity"],
        "unit": s["unit"], "n_points": n, "forms": names, "tolerance": s["tolerance"],
        "spread": spread, "spread_rel": spread_rel, "spread_point": i_max,
        "lower": lower, "upper": upper, "reference_check": ref_check,
        "blockers": blockers, "warns": warns, "notes": notes,
    }


# ---------------------------------------------------------------- self-test
def _q(**kw):
    base = {
        "case_id": "selftest",
        "quantity": "probe_temperature",
        "unit": "K",
        "model_form_tolerance": 0.1,
        "tolerance_basis": "declared by the reviewer for this quantity",
        "model_forms": {
            "linear_in_t": {"predictions": [1.0, 1.5, 2.0], "basis": "first-order closure"},
            "quadratic_in_t": {"predictions": [1.0, 1.25, 2.0], "basis": "second-order closure"},
        },
    }
    for k, v in kw.items():
        if v is _DROP:
            base.pop(k, None)
        else:
            base[k] = v
    return base


class _Drop:
    def __repr__(self):
        return "<DROP>"


_DROP = _Drop()


def self_test():
    """Analytic assertions. Expected envelope numbers are computed by hand in the comments."""
    ok, fail = 0, []

    def expect(name, cond):
        nonlocal ok
        if cond:
            ok += 1
        else:
            fail.append(name)

    def res(spec):
        return evaluate(spec)

    # 包络宽：点0 1.0 vs 1.0 -> 0；点1 1.5 vs 1.25 -> 0.25；点2 2.0 vs 2.0 -> 0。spread = 0.25
    r = res(_q())
    expect("S1 spread is the widest point (0.25)", abs(r["spread"] - 0.25) < 1e-12)
    expect("S2 spread point index is 1", r["spread_point"] == 1)
    expect("S3 0.25 > 0.1 is model_form_dominant", r["state"] == "model_form_dominant")
    expect("S4 dominant exits 2", r["exit"] == EXIT_BLOCK)
    expect("S5 envelope recorded per point",
           r["lower"] == [1.0, 1.25, 2.0] and r["upper"] == [1.0, 1.5, 2.0])

    # 容差放大到 0.3：同一包络应变成 parameter_dominant
    r2 = res(_q(model_form_tolerance=0.3))
    expect("S6 tolerance 0.3 flips the verdict", r2["state"] == "parameter_dominant" and r2["exit"] == EXIT_OK)

    # 相对量：max|mean| = 2.0，spread 0.25 -> 0.125
    expect("S7 relative spread 0.125", abs(r2["spread_rel"] - 0.125) < 1e-12)

    # 两条曲线完全相同 -> spread 0
    same = _q(model_forms={"a": {"predictions": [1.0, 2.0]}, "b": {"predictions": [1.0, 2.0]}})
    r3 = res(same)
    expect("S8 identical forms give zero spread", r3["spread"] == 0.0 and r3["state"] == "parameter_dominant")

    # 单形式：不足以估计模型形式不确定性
    one = _q(model_forms={"only": {"predictions": [1.0, 2.0]}})
    r4 = res(one)
    expect("S9 single form is insufficient", r4["state"] == "insufficient_forms" and r4["exit"] == EXIT_BLOCK)
    expect("S9b single form spread stays None", r4["spread"] is None)

    # 容差缺失没有默认值
    r5 = res(_q(model_form_tolerance=_DROP))
    expect("S10 missing tolerance is a usage error", r5["state"] == "invalid_spec" and r5["exit"] == EXIT_USAGE)
    expect("S11 message says the tolerance belongs to the caller",
           any("belongs to the caller" in b for b in r5["blockers"]))

    # 容差非正
    r6 = res(_q(model_form_tolerance=0))
    expect("S12 zero tolerance rejected", r6["state"] == "invalid_spec" and r6["exit"] == EXIT_USAGE)

    # 长度不一致
    bad = _q(model_forms={"a": {"predictions": [1.0, 2.0, 3.0]},
                          "b": {"predictions": [1.0, 2.0]}})
    r7 = res(bad)
    expect("S13 length mismatch rejected", r7["state"] == "invalid_spec")

    # 非有限数
    nan = _q(model_forms={"a": {"predictions": [1.0, float("nan"), 3.0]},
                          "b": {"predictions": [1.0, 2.0, 3.0]}})
    r8 = res(nan)
    expect("S14 nan rejected", r8["state"] == "invalid_spec")

    # 参考值落在包络内：点0 1.0..1.0、点1 1.25..1.5、点2 2.0..2.0 -> ref [1.0, 1.4, 2.0] 在内
    inside = _q(reference={"source": "analytic", "predictions": [1.0, 1.4, 2.0]},
                model_form_tolerance=0.3)
    r9 = res(inside)
    expect("S15 reference inside envelope is not a blocker",
           r9["reference_check"]["covers_reference"] is True and r9["state"] == "parameter_dominant")
    expect("S16 best form is linear (max err 0.10 at point1, quadratic is 0.15)",
           r9["reference_check"]["best_form"] == "linear_in_t")
    expect("S16b worst form is quadratic", r9["reference_check"]["worst_form"] == "quadratic_in_t")

    # 参考值落在包络外：点1 传 1.6 > 1.5
    outside = _q(reference={"source": "analytic", "predictions": [1.0, 1.6, 2.0]},
                 model_form_tolerance=0.3)
    r10 = res(outside)
    expect("S17 reference outside envelope is a blocker", r10["state"] == "form_set_incomplete")
    expect("S18 outside points recorded", r10["reference_check"]["outside_points"] == [1])

    # 容差未说明来源 -> 只有 warning
    r11 = res(_q(model_form_tolerance=0.3, tolerance_basis=_DROP))
    expect("S19 blank tolerance_basis only warns",
           any("tolerance_basis" in w for w in r11["warns"]) and r11["exit"] == EXIT_OK)

    # 均值恰为 0（两条形式对称）：相对量不可定义，只能给绝对包络
    zero = _q(model_forms={"a": {"predictions": [1e-15, 0.0]}, "b": {"predictions": [-1e-15, 0.0]}},
              model_form_tolerance=0.01)
    r12 = res(zero)
    expect("S20 relative spread undefined at zero mean", r12["spread_rel"] is None)

    # 恰好相等：spread 0.25、容差 0.25 -> 不判 dominant，并给出边界提示
    exact = res(_q(model_form_tolerance=0.25))
    expect("S21 equal to tolerance is not dominant", exact["state"] == "parameter_dominant")
    expect("S22 boundary note emitted", any("boundary" in x for x in exact["notes"]))

    # 非 dict 输入
    r13 = evaluate("not a spec")
    expect("S23 non-object spec rejected", r13["state"] == "invalid_spec")

    expect("S24 assertion count >= 25", ok + len(fail) >= 25)

    print("model_form_uncertainty.py %s self-test: %d assertions, %d ok, %d failed"
          % (VERSION, ok + len(fail), ok, len(fail)))
    for f in fail:
        print("  [XX] " + f)
    if not fail:
        print("selftest: PASS")
    return 0 if not fail else 1


def render(r):
    lines = ["%s -> %s" % (r.get("case_id"), r["state"].upper())]
    if r.get("spread") is not None:
        lines.append("  spread=%.6g %s at point %s, tolerance=%.6g"
                     % (r["spread"], r.get("unit") or "", r.get("spread_point"), r["tolerance"]))
        if r.get("spread_rel") is not None:
            lines.append("  spread_rel=%.4f of max|mean|" % r["spread_rel"])
    for b in r["blockers"]:
        lines.append("  [BLOCK] " + b)
    for w in r["warns"]:
        lines.append("  [WARN ] " + w)
    for n in r["notes"]:
        lines.append("  [NOTE ] " + n)
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="SIM-002 G1 model-form uncertainty")
    ap.add_argument("--spec", help="path to a spec JSON")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--version", action="store_true")
    a = ap.parse_args(argv)

    if a.version:
        print(VERSION)
        return 0
    if a.self_test:
        return self_test()
    if not a.spec:
        ap.print_help()
        return EXIT_USAGE

    try:
        with open(a.spec, "r", encoding="utf-8") as f:
            spec = json.load(f)
    except FileNotFoundError:
        sys.stderr.write("READ_FAILED: %s not found\n" % a.spec)
        return EXIT_USAGE
    except ValueError as e:
        sys.stderr.write("READ_FAILED: %s is not valid JSON: %s\n" % (a.spec, e))
        return EXIT_USAGE

    r = evaluate(spec)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(render(r))
    return r["exit"]


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
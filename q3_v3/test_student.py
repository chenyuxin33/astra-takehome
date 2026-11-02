"""Interface and rule checks for student.py.

    python test_student.py

Exits non-zero if any check fails. Uses only the `audit` and `validation`
sets from splits.py; does not score PUBLIC and never touches HELD_OUT.
"""

from __future__ import annotations

import math
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import audit_run  # noqa: E402
import splits  # noqa: E402
import student  # noqa: E402
from tasks import ellipses  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"  [{detail}]" if detail and not cond else ""))


SRC = (HERE / "student.py").read_text()
STUDENT_IMPORTS = {"numpy", "math"}
STUDENT_FROM = {"data": {"render"}, "__future__": {"annotations"}}


def main() -> int:
    _, _, audit_imgs = splits.load("audit")
    _, _, val = splits.load("validation")

    print("rules")
    v = audit_run.static_scan(SRC, allowed_imports=STUDENT_IMPORTS, allowed_from=STUDENT_FROM)
    check("static scan clean (imports numpy, math, data.render only; no PUBLIC/HELD_OUT, "
          "no hidden state)", not v, v)
    planted = SRC + "\nfrom data import PUBLIC_PARAMS\n"
    check("static scan would catch the student importing PUBLIC_PARAMS",
          audit_run.static_scan(planted, allowed_imports=STUDENT_IMPORTS, allowed_from=STUDENT_FROM))

    # the student needs nothing from data.py except render: run it against a
    # stand-in `data` module that exposes only render, in a fresh process
    probe = textwrap.dedent(f"""
        import sys, types, json, importlib.util
        sys.path.insert(0, {str(HERE)!r})
        spec = importlib.util.spec_from_file_location("real_data", {str(HERE / 'data.py')!r})
        real = importlib.util.module_from_spec(spec); spec.loader.exec_module(real)
        fake = types.ModuleType("data"); fake.render = real.render
        sys.modules["data"] = fake
        import student
        imgs = json.loads(sys.stdin.read())
        zs = [student.encode(im) for im in imgs]
        print(json.dumps([zs, [student.decode(z) for z in zs]]))
    """)
    import json
    r = subprocess.run([sys.executable, "-c", probe], input=json.dumps(audit_imgs.tolist()),
                       capture_output=True, text=True, cwd=HERE)
    ok = r.returncode == 0
    if ok:
        zs, qs = json.loads(r.stdout)
        ref_z = [student.encode(list(im)) for im in audit_imgs]
        ok = zs == ref_z and qs == [student.decode(z) for z in ref_z]
    check("identical outputs when `data` exposes only render (fresh process)", ok, r.stderr[-300:])

    print("determinism / channel")
    a = [student.encode(list(im)) for im in audit_imgs]
    b = [student.encode(list(im)) for im in audit_imgs]
    check("repeated encode calls identical", a == b)
    check("repeated decode calls identical",
          [student.decode(z) for z in a] == [student.decode(z) for z in b])
    d = audit_run.dynamic_checks(SRC, audit_imgs)
    check("isolated compile: 6 finite / 256 finite, two fresh compilations agree, reverse order "
          "agrees, encode and decode in separate fresh processes agree", not d, d)

    print("latent interface")
    Z = np.array([student.encode(list(im)) for im in val])
    check("validation latents: 6 finite numbers each", Z.shape == (len(val), 6) and np.isfinite(Z).all())
    check("bounds respected and b <= a", (Z >= np.where(np.isinf(student.LO), -np.inf, student.LO)).all()
          and (Z <= np.where(np.isinf(student.HI), np.inf, student.HI)).all()
          and (Z[:, 3] <= Z[:, 2]).all())
    check("theta canonical in [0, pi)", ((Z[:, 4] >= 0) & (Z[:, 4] < math.pi)).all())
    for name, bad in (("5 numbers", [8, 8, 3, 2, 0]), ("NaN", [8, 8, 3, 2, 0, float("nan")]),
                      ("inf", [8, 8, 3, 2, float("inf"), 1]), ("negative axis", [8, 8, -3, 2, 0, 1])):
        try:
            student.decode(bad)
            raised = False
        except ValueError:
            raised = True
        check(f"decode raises on a malformed latent ({name})", raised)
    imgs = val[:8]
    check("shipped evaluator rejects a 5-number student latent",
          ellipses.evaluate((lambda im: student.encode(im)[:5], student.decode), images=imgs)
          == float("-inf"))
    check("shipped evaluator rejects a NaN student latent",
          ellipses.evaluate((lambda im: student.encode(im)[:5] + [float("nan")], student.decode),
                            images=imgs) == float("-inf"))
    check("shipped evaluator scores the student finitely",
          math.isfinite(ellipses.evaluate(student.fns(), images=imgs)))

    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

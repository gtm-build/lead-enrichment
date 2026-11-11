"""Command line.

  python -m leadenrich <step> --settings settings.toml     run one step
  python -m leadenrich all --settings settings.toml        run every step in order, stop at the first refusal
  python -m leadenrich demo --folder runs/demo             the whole run on invented data, offline, no keys

Steps, in order: prepare, controls, lookup, match, crawl, people, addresses, lemlist, verify, build, check,
summary. The paid steps are lookup and verify (and the small control tasks in controls).
"""
import argparse
import os
import sys

from .config import load_settings
from .pipeline import STEPS, Clients, StepRefused

HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv=None):
    names = [n for n, _ in STEPS]
    ap = argparse.ArgumentParser(prog="leadenrich", description="CSV of company names to verified campaign leads")
    ap.add_argument("step", choices=names + ["all", "demo"])
    ap.add_argument("--settings", help="path to your settings TOML file")
    ap.add_argument("--skip", action="append", default=[], help="a step to leave out of 'all' (for example people)")
    ap.add_argument("--folder", help="write the run here instead of the folder named in the settings")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    if a.step != "demo" and not a.settings:
        ap.error("--settings is required")
    s = load_settings(a.settings or os.path.join(HERE, "..", "sample", "demo-settings.toml"))
    if a.folder:
        s["run"]["folder"] = os.path.abspath(a.folder)
    os.makedirs(s["run"]["folder"], exist_ok=True)
    if a.step == "demo":
        from .offline import demo_clients
        clients, todo = demo_clients(s), STEPS
    else:
        clients = Clients(s)
        todo = STEPS if a.step == "all" else [(n, f) for n, f in STEPS if n == a.step]
    for name, fn in todo:
        if name in a.skip:
            continue
        print(f"\n== {name}")
        try:
            fn(s, clients)
        except StepRefused as e:
            print(f"REFUSED: {e}")
            return 2
    print(f"\nrun folder: {s['run']['folder']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

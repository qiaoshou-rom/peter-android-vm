#!/usr/bin/env python3
"""Fangzhou self-heal prescription generator (invented 2026-12-28, route A).

Pain: every failed sample used to need a human to read the log, find the
dead point, and hand-write a framework-plugin stub (music/password/todo
each took a manual round). GitHub has no tool that turns apksim/simulator
failure logs into plugin prescriptions, so this invents one:

  log -> fatal fingerprint -> heal recipe (+ Java snippet) -> registry

Recipes are data, not code edits: state/heal-registry.json accumulates
fingerprints with occurrence counts so repeat failures are recognised
instantly and new ones get a generated stub plan instead of a blank page.
Nothing is auto-applied to the plugin jar; a human/window run still
validates each recipe (判据 in STATUS.md). Opt-out: PETER_FANGZHOU_HEAL=0.
"""
import argparse, hashlib, json, os, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY = ROOT / "state" / "heal-registry.json"

# --- signature rules: (kind, regex, recipe builder) -------------------------
# Each builder returns dict(action, route, confidence, target, java_hint).
# route: plugin-heal (stub can save it) / simulator / vm / upstream.

def _default_for(ret):
    return {"boolean": "false", "void": "null"}.get(
        ret, "0" if ret in ("int", "long", "short", "byte", "float",
                            "double", "char") else "null/empty")

def r_uoe(m):
    ret, iface, meth = m.group(1), m.group(2), m.group(3)
    return dict(
        target=f"{iface}.{meth}", route="plugin-heal", confidence="high",
        action=f"degrade-wrap {iface}: catch UnsupportedOperationException "
               f"from {meth}, return {_default_for(ret)} for {ret}, log gap",
        java_hint=f'// wrap {iface} in Proxy; on UOE from "{meth}" '
                  f'return {_default_for(ret)} ({ret})')

def r_npe_null_service(m):
    iface, meth, getter = m.group(1), m.group(2), m.group(3)
    return dict(
        target=f"{iface}.{meth}", route="plugin-heal", confidence="high",
        action=f"install no-op {iface} proxy where {getter}() returns null "
               f"(only if field still null; never replace a real service)",
        java_hint=f'// Proxy.newProxyInstance({iface}.class, degrade-by-'
                  f'return-type) -> set static field behind {getter}()')

def r_name_not_found(m):
    pkg = m.group(1)
    return dict(
        target=f"package:{pkg}", route="plugin-heal", confidence="high",
        action=f"pre-register package \"{pkg}\" via plugin addPackage "
               f"(include signatures/signingInfo or service start dies "
               f"one layer later: music v1->v2 lesson)",
        java_hint=f'// ctx.addPackage(pi("{pkg}", FLAG_SYSTEM, sig), List.of())')

def r_unsafe(m):
    return dict(target="sun.misc.Unsafe", route="vm", confidence="high",
                action="sandbox policy gap, do not stub; route to VM line",
                java_hint="// no heal: route=vm")

def r_no_class(m):
    cls = m.group(1)
    return dict(target=cls, route="simulator", confidence="medium",
                action=f"missing class {cls}: check classpath/shadow gap, "
                       f"try simulator deep layer before stubbing",
                java_hint="// no heal yet: verify class origin first")

def r_no_method(m):
    return dict(target=m.group(1), route="upstream", confidence="medium",
                action="framework method missing in engine build; "
                       "record gap, route simulator/VM, upstream issue",
                java_hint="// no heal: engine version gap")

def r_native(m):
    lib = m.group(1)
    return dict(target=lib, route="simulator", confidence="medium",
                action=f"native lib {lib} unresolved: check ABI/shim "
                       f"(jnigraphics lesson: guest-lib copy + shim), "
                       f"else arm64-bridge/VM",
                java_hint="// no heal: native resolution gap")

def r_platform_sig(m):
    return dict(target="android package signatures", route="plugin-heal",
                confidence="high",
                action="registered android package lacks signatures/"
                       "signingInfo; add placeholder Signature (music v2)",
                java_hint="// pi.signatures + pi.signingInfo on addPackage")

def r_lost_network(m):
    return dict(target="network stack", route="vm", confidence="high",
                action="guest system_server lost network stack (mem-path "
                       "anti-suicide/wifi-off lesson); VM-line retry in "
                       "window, not a plugin stub",
                java_hint="// no heal: vm boot stability")

RULES = [
    ("platform-signature",
     re.compile(r"IllegalStateException: Platform signature not found"),
     r_platform_sig),
    ("lost-network-stack",
     re.compile(r"IllegalStateException: Lost network stack"),
     r_lost_network),
    ("uoe-outline",
     re.compile(r"UnsupportedOperationException: sorry, not supporting "
                r"public abstract ([\w.$\[\]]+) ([\w.$]+)\.(\w+)\("), r_uoe),
    ("npe-null-service",
     re.compile(r'NullPointerException: Cannot invoke "([\w.$]+)\.(\w+)'
                r'\([^"]*\)" because the return value of "([\w.$]+\.\w+)\(\)"'
                r" is null"), r_npe_null_service),
    ("name-not-found",
     re.compile(r"PackageManager\$NameNotFoundException: ([a-z][\w]*(?:\.[\w]+)*)(?![\w ]*is not installed)"),
     r_name_not_found),
    ("unsafe",
     re.compile(r"SecurityException: Unsafe"), r_unsafe),
    ("no-class",
     re.compile(r"(?:NoClassDefFoundError|ClassNotFoundException): "
                r"([\w.$/]+)"), r_no_class),
    ("no-method",
     re.compile(r"NoSuchMethodError: ([\w$]+(?:\.[\w$]+)+)"), r_no_method),
    ("native-link",
     re.compile(r"UnsatisfiedLinkError: (?:dlopen failed: )?\"?([\w./-]+\.so)"),
     r_native),
]

FATAL_HINT = re.compile(r"FATAL EXCEPTION|failed to start|the app crashed|"
                        r"exit 10|Process\.killProcess")

def scan_text(text, source):
    """Return recipes found near fatal context (noise like CloseGuard,
    which never matches a rule, is ignored by construction)."""
    lines = text.splitlines()
    fatal_at = [i for i, ln in enumerate(lines) if FATAL_HINT.search(ln)]
    out, seen = [], set()
    for kind, rx, build in RULES:
        for m in rx.finditer(text):
            line_no = text.count("\n", 0, m.start())
            if fatal_at and min(abs(line_no - f) for f in fatal_at) > 12:
                continue  # mention far from any fatal: not the dead point
            rec = build(m)
            fp = hashlib.sha256(
                f"{kind}|{rec['target']}".encode()).hexdigest()[:12]
            if fp in seen:
                continue
            seen.add(fp)
            out.append(dict(fingerprint=fp, kind=kind, source=source, **rec))
    return out

def merge_registry(path, recipes):
    reg = {}
    if path.exists():
        try:
            reg = json.loads(path.read_text())
        except Exception:
            reg = {}
    for r in recipes:
        e = reg.get(r["fingerprint"])
        if e:
            if r["source"] not in e["sources"]:
                e["sources"].append(r["source"])
            e["count"] = len(e["sources"])
        else:
            reg[r["fingerprint"]] = {**r, "count": 1,
                                     "sources": [r.pop("source")]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reg, ensure_ascii=False, indent=1))
    return reg

def selftest():
    cases = [
        ("logs/apksim-music-20261228-063927.log", "name-not-found"),
        ("logs/apksim-password-20261228-063927.log", "uoe-outline"),
        ("logs/apksim-todo-20261228-063927.log", "npe-null-service"),
        ("logs/apksim-store-20261228-063927.log", "unsafe"),
        ("logs/apksim-notes-20261228-063816.log", None),
        ("logs/apksim-calendar-20261228-063816.log", None),
    ]
    ok = 0
    for rel, want in cases:
        p = ROOT / rel
        kinds = [r["kind"] for r in scan_text(p.read_text(errors="replace"), rel)]
        got = kinds[0] if kinds else None
        passed = got == want
        ok += passed
        print(f"{'PASS' if passed else 'FAIL'} {rel}: want={want} got={kinds}")
    # Generalisation: unseen interface/service must still get a recipe,
    # proving this is not four hard-coded answers.
    synth = ('E/AndroidRuntime: FATAL EXCEPTION: main\n'
             'java.lang.UnsupportedOperationException: sorry, not supporting '
             'public abstract android.app.ActivityManager$RunningTaskInfo '
             'android.app.IActivityManager.getRunningTasks(int) yet!\n'
             'E/AndroidRuntime: FATAL EXCEPTION: worker\n'
             'java.lang.NullPointerException: Cannot invoke '
             '"android.os.IUserManager.getUserInfo(int)" because the return '
             'value of "android.os.UserManager.getService()" is null\n')
    kinds = sorted(r["kind"] for r in scan_text(synth, "<synthetic>"))
    passed = kinds == ["npe-null-service", "uoe-outline"]
    ok += passed
    print(f"{'PASS' if passed else 'FAIL'} synthetic-unseen: {kinds}")
    print(f"selftest {ok}/{len(cases) + 1}")
    return 0 if ok == len(cases) + 1 else 1

def main():
    if os.environ.get("PETER_FANGZHOU_HEAL") == "0":
        print("[fangzhou-heal] disabled by PETER_FANGZHOU_HEAL=0")
        return 0
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("logs", nargs="*", help="log files to diagnose")
    ap.add_argument("--scan", metavar="DIR", help="scan all *.log in DIR")
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    ap.add_argument("--no-registry", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    files = [Path(x) for x in a.logs]
    if a.scan:
        files += sorted(Path(a.scan).glob("*.log"))
    if not files:
        ap.error("give log files or --scan DIR")
    t0 = time.time()
    all_rec, fatal_files, healed_files = [], 0, 0
    for f in files:
        text = f.read_text(errors="replace")
        recs = scan_text(text, str(f))
        if FATAL_HINT.search(text):
            fatal_files += 1
            healed_files += bool(recs)
        all_rec += recs
    for r in all_rec:
        print(f"[{r['fingerprint']}] {r['kind']} {r['target']} "
              f"-> {r['route']} ({r['confidence']}) {r['source']}")
        print(f"    {r['action']}")
        print(f"    {r['java_hint']}")
    dt = time.time() - t0
    print(f"files={len(files)} fatal_files={fatal_files} "
          f"classified={healed_files} recipes={len(all_rec)} "
          f"unique={len({r['fingerprint'] for r in all_rec})} "
          f"wall={dt:.2f}s")
    if not a.no_registry and all_rec:
        reg = merge_registry(Path(a.registry), all_rec)
        print(f"registry {a.registry}: {len(reg)} fingerprints")
    return 0

if __name__ == "__main__":
    sys.exit(main())

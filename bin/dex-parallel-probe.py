#!/usr/bin/env python3
"""Fangzhou dex parallel-conversion probe (2026-12-28, GitHub round).

dex2jar has no parallel switch; multi-dex APKs convert serially inside
android-simulator (todo 84.6s, AntennaPod 38.9s measured). This probe
splits an APK's classes*.dex and converts each dex in its own JVM
process with the project's existing dex-tools jar, serial vs parallel,
verifying identical class counts. Evidence for a future simulator
convert-only / pre-convert pipeline; does not change engine behavior.

Usage: dex-parallel-probe.py APK [--jobs N] [--xmx MB]
"""
import argparse, concurrent.futures, os, shutil, subprocess, sys, tempfile, time, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JAVA = os.path.join(ROOT, "runtime/java/bin/java")
DEXJAR = os.path.join(ROOT, "runtime/linux-apk/android-simulator-1.31.0/lib-dex2jar/*")
MAIN = "com.googlecode.dex2jar.tools.Dex2jarCmd"

def convert(dex_path, out_jar, xmx):
    t0 = time.time()
    r = subprocess.run([JAVA, f"-Xmx{xmx}m", "-cp", DEXJAR, MAIN, "-f", "-o", out_jar, dex_path],
                       capture_output=True, text=True, timeout=600)
    dt = time.time() - t0
    n = 0
    if os.path.exists(out_jar):
        with zipfile.ZipFile(out_jar) as z:
            n = sum(1 for x in z.namelist() if x.endswith(".class"))
    return dt, r.returncode, n, (r.stderr or r.stdout)[-300:]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("apk"); ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--xmx", type=int, default=256)
    a = ap.parse_args()
    with zipfile.ZipFile(a.apk) as z:
        dexes = sorted(n for n in z.namelist() if n.startswith("classes") and n.endswith(".dex"))
        if len(dexes) < 2:
            print(f"only {len(dexes)} dex, parallel probe n/a"); return 2
        tmp = tempfile.mkdtemp(prefix="dexpar-")
        try:
            paths = []
            for d in dexes:
                p = os.path.join(tmp, d)
                with open(p, "wb") as f: f.write(z.read(d))
                paths.append(p)
            print(f"apk={os.path.basename(a.apk)} dex={len(paths)} jobs={a.jobs} xmx={a.xmx}m")
            t0 = time.time(); serial = [convert(p, p + ".serial.jar", a.xmx) for p in paths]
            s_wall = time.time() - t0
            t0 = time.time()
            with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
                par = list(ex.map(lambda p: convert(p, p + ".par.jar", a.xmx), paths))
            p_wall = time.time() - t0
            for d, s, q in zip(dexes, serial, par):
                print(f"{d}: serial {s[0]:.2f}s rc={s[1]} classes={s[2]} | par {q[0]:.2f}s rc={q[1]} classes={q[2]}")
                if s[2] != q[2] or s[1] != 0 or q[1] != 0:
                    print("MISMATCH", s[3], q[3]); return 1
            print(f"serial_wall={s_wall:.2f}s parallel_wall={p_wall:.2f}s speedup={s_wall/max(p_wall,0.001):.2f}x")
            return 0
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())

"""Where does the publisher's memory go? Builds each node the way publisher.cycle() does and
prints the process's resident memory after each one, plus what api's caches hold.

READ-ONLY for the record: build() computes payloads and writes nothing to Firebase. The two
nodes with side effects are skipped on purpose: paper_book (steps the paper book) and the
options agents (record agent decisions). Run it with the publisher STOPPED, after the close:

    cd /home/ubuntu && set -a && . ./.env && set +a && .venv/bin/python publisher_mem_probe.py
"""
import gc
import os
import sys
import time

import project_paths  # noqa: F401  (sets up imports the way the services do)

SKIP = {"paper_book"}          # side effects: steps the paper book


def rss_mb():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return float("nan")


def frame_mb(v):
    try:
        import pandas as pd
        if isinstance(v, pd.DataFrame):
            return v.memory_usage(deep=True).sum() / 1e6
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def cache_report(api):
    parts = getattr(api, "_parts", {})
    by_day = {}
    for path, (_, df) in parts.items():
        d = path.split("date=")[1].split(os.sep)[0] if "date=" in path else "?"
        by_day[d] = by_day.get(d, 0.0) + frame_mb(df)
    print("   api._parts:", len(parts), "files ·", {d: round(m, 1) for d, m in sorted(by_day.items())}, "MB")
    big = []
    for k, (_, v) in getattr(api, "_cache", {}).items():
        m = frame_mb(v)
        if m == 0 and isinstance(v, (tuple, list)):
            m = sum(frame_mb(x) for x in v)
        big.append((m, k))
    big.sort(reverse=True)
    print("   api._cache:", len(big), "entries · biggest", [(k, round(m, 1)) for m, k in big[:5]])


def main():
    import api
    import publisher
    print(f"start {rss_mb():.0f} MB")
    nodes = [n for n in publisher.CADENCE if n not in SKIP]
    last = rss_mb()
    for n in nodes:
        t0 = time.time()
        try:
            out = publisher.build(n)
            size = len(str(out)) / 1024 if out is not None else 0
            err = ""
        except Exception as e:  # noqa: BLE001
            size, err = 0, f"  ERROR {type(e).__name__}: {e}"
        now = rss_mb()
        print(f"{n:14s} +{now - last:7.0f} MB  -> {now:6.0f} MB  ({time.time() - t0:5.1f}s, payload {size:6.0f} KB){err}", flush=True)
        last = now
    print("--- after all nodes")
    cache_report(api)
    try:
        import agentdesk_api
        t0 = time.time()
        agentdesk_api.publish()
        now = rss_mb()
        print(f"{'agentdesk':14s} +{now - last:7.0f} MB  -> {now:6.0f} MB  ({time.time() - t0:5.1f}s)")
        last = now
    except Exception as e:  # noqa: BLE001
        print("agentdesk ERROR", e)
    publisher.release_memory(every=0)
    gc.collect()
    print(f"after release_memory: {rss_mb():.0f} MB")
    api._parts.clear()
    api._cache.clear()
    gc.collect()
    try:
        publisher._libc().malloc_trim(0)
    except Exception:  # noqa: BLE001
        pass
    print(f"after clearing api caches + trim: {rss_mb():.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""firebase/next/strat-info.js: every strategy on the page is explained, with indicators and a drawable sketch."""
import json
import os
import shutil
import subprocess

import pytest

import project_paths
import strategies_meta as M

NODE = shutil.which("node")


@pytest.fixture(scope="module")
def info():
    if not NODE:
        pytest.skip("node is not installed")
    src = os.path.join(project_paths.ROOT, "firebase", "next", "strat-info.js").replace("\\", "/")
    js = f"global.window={{}};eval(require('fs').readFileSync('{src}','utf8'));process.stdout.write(JSON.stringify(window.STRAT_INFO))"
    return json.loads(subprocess.run([NODE, "-e", js], capture_output=True, check=True).stdout.decode("utf-8"))


def test_every_rule_is_explained_and_nothing_else(info):
    assert set(info["RULES"]) == {r[0] for r in M.RULES}
    assert set(info["SWING"]) == {r[0] for r in M.SWING}


def test_each_explanation_is_complete(info):
    for where in ("RULES", "SWING"):
        for i, x in info[where].items():
            assert x["tf"] and x["sees"].endswith((".", "?")) and x["good"].endswith(".") and x["bad"].endswith("."), i
            assert len(x["enter"]) >= 1 and len(x["exit"]) >= 1 and all(t.endswith(".") for t in x["enter"] + x["exit"]), i
            assert x["ind"] and all(k in info["IND"] and v for k, v in x["ind"]), i
            k = x["sk"]
            assert all(0 <= v <= 100 for v in k["p"]) and 0 <= k["i"] < k["o"] < len(k["p"]), i
            for _, v in k["l"]:
                assert (isinstance(v, list) and len(v) == len(k["p"])) or (not isinstance(v, list) and 0 <= v <= 100), i


def test_no_indicator_is_described_but_unused(info):
    used = {k for w in ("RULES", "SWING") for x in info[w].values() for k, _ in x["ind"]}
    assert used == set(info["IND"])

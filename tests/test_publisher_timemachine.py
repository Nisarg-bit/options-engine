"""publisher: the timemachine node reads sf_timemachine's file and only that."""
import json

import publisher as PUB


def test_timemachine_payload(tmp_path):
    p = tmp_path / "tm.json"
    assert PUB.timemachine_payload(str(p)) is None                    # nothing replayed yet
    p.write_text("{not json")
    assert PUB.timemachine_payload(str(p)) is None
    p.write_text(json.dumps({"date": "2026-11-25", "candidates": []}))
    assert PUB.timemachine_payload(str(p)) == {"date": "2026-11-25", "candidates": []}
    assert PUB.CADENCE["timemachine"] == 60


def test_publish_timemachine_all_sends_only_what_moved(tmp_path, monkeypatch):
    sent = []

    class Ref:
        def update(self, d):
            sent.append(d)

    class DB:
        def reference(self, path):
            assert path == "/timemachine"
            return Ref()
    monkeypatch.setattr(PUB, "db", lambda: DB())
    PUB._tm_seen.clear()
    assert PUB.publish_timemachine_all(base=str(tmp_path)) == ""              # nothing swept yet
    (tmp_path / "sym").mkdir()
    (tmp_path / "index.json").write_text(json.dumps({"rows": [{"symbol": "M&M"}]}))
    (tmp_path / "sym" / "M_M.json").write_text(json.dumps({"symbol": "M&M", "status": "no_breakout"}))
    assert "2 parts" in PUB.publish_timemachine_all(base=str(tmp_path))
    assert set(sent[0]) == {"index", "sym/M_M"}
    assert PUB.publish_timemachine_all(base=str(tmp_path)) == "" and len(sent) == 1

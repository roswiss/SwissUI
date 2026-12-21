"""Regression tests for optimistic merging across independent MCP processes."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import json
import multiprocessing
import os
from pathlib import Path
import sys

import pytest

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
import canvas_workbook as workbook  # noqa: E402
import rui_canvas as canvas  # noqa: E402
import rui_core as core  # noqa: E402
import rui_mcp  # noqa: E402


def layer(node_id, parent="slot", **attrs):
    return {"op": "create", "id": node_id, "parent": parent,
            "position": [8, 12], "size": [120, 60], **attrs}


def branch(agent, top=None):
    panel = top or agent + "-panel"
    return [
        layer(panel, name=agent, radius=4, layout={"mode":"column", "gap":3}),
        layer(agent + "-child", panel, index=0),
        layer(agent + "-caption", agent + "-child", type="text", text=agent),
        {"op":"edit", "id":agent + "-caption", "fontSize":15},
        layer(agent + "-sibling", type="text", text=agent),
    ]


def call(path, ops, **params):
    data, _ = rui_mcp.Session().call("rui_canvas", {"path":str(path), "ops":ops, **params})
    assert data["ok"], data.get("errors")
    return data


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "approved_projects", lambda: [str(tmp_path)])
    monkeypatch.setattr(core, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(core, "live", lambda *args, **kwargs: None)
    path = tmp_path / "shared.json"
    path.write_bytes((AI / "templates" / "canvas.json").read_bytes())
    initial = call(path, [layer("shell", "main-gui"), layer("slot", "shell"),
                          layer("kept"), layer("outside", "shell")])
    return path, initial["revision"]


def nodes(path):
    doc = json.loads(path.read_bytes())
    entries = list(canvas.tree(canvas.base(doc)))
    index = {n["id"]: n for n, _ in entries}
    assert len(entries) == len(index), "Doppelte Ebenen-ID"
    return index


def assert_branch(index, agent, panel=None):
    panel = panel or agent + "-panel"
    parent = index[panel]
    assert parent["name"] == agent
    assert agent + "-child" in [item["id"] for item in parent["children"]]
    child = index[agent + "-child"]
    assert child["children"][0]["id"] == agent + "-caption"
    assert child["children"][0]["properties"]["Text"] == agent
    assert child["children"][0]["properties"]["TextSize"] == 15
    assert index[agent + "-sibling"]["properties"]["Text"] == agent
    assert index[panel + "-listlayout"]["properties"]["Padding"]["value"] == [0, 3]


def test_stale_revision_keeps_both_nested_batches_in_commit_order(project):
    path, base = project
    first = call(path, branch("left"), thread="left", revision=base, merge=True)
    first_bytes = path.read_bytes()
    probe = call(path, branch("right"), thread="right", revision=base, merge=True, dryRun=True)
    assert probe["ok"] and not probe["written"] and path.read_bytes() == first_bytes
    second = call(path, branch("right"), thread="right", revision=base, merge=True)
    assert second["previous"] == first["revision"]
    assert (canvas.snapshots(path) / first["revision"]).read_bytes() == first_bytes
    index = nodes(path)
    assert_branch(index, "left")
    assert_branch(index, "right")
    assert [s["id"] for s in index["slot"]["children"]] == [
        "kept", "left-panel", "left-sibling", "right-panel", "right-sibling"]


@pytest.mark.parametrize("other, incoming", [
    ([layer("taken", "outside")], [layer("fresh"), layer("taken", "fresh")]),
    ([layer("fresh")], [layer("another", "fresh")]),
    ([layer("other")], [layer("nested", "future"), layer("future")]),
    ([layer("other")], [layer("dup"), layer("dup")]),
    ([layer("other")], [layer("kept")]),
    ([layer("other")], [layer("ours", index=0)]),
    ([layer("other")], [layer("ours", className="UIPadding")]),
    ([layer("other")], [layer("ours", type="screen")]),
    ([layer("other", index=0)], [layer("ours")]),
    ([{"op":"move", "id":"slot", "dx":17}], [layer("ours")]),
    ([{"op":"edit", "id":"shell", "name":"Updated"}], [layer("ours")]),
    ([{"op":"edit", "id":"slot", "locked":True}], [layer("ours")]),
    ([{"op":"edit", "id":"shell", "locked":True}], [layer("ours")]),
    ([{"op":"layout", "id":"slot", "mode":"row"}], [layer("ours")]),
    ([{"op":"layout", "id":"shell", "mode":"row"}], [layer("ours")]),
    ([{"op":"reparent", "id":"slot", "parent":"outside"}], [layer("ours")]),
    ([{"op":"remove", "id":"slot"}], [layer("ours")]),
    ([{"op":"remove", "id":"kept"}], [layer("kept", "outside")]),
    ([{"op":"remove", "id":"kept"}], [layer("ours")]),
    ([{"op":"viewport", "size":[640, 360]}], [layer("ours")]),
    ([{"op":"move", "id":"kept", "dx":11}], [layer("ours"), {"op":"edit","id":"kept","name":"Late"}]),
    ([layer("other")], [layer("ours"), {"op":"remove","id":"kept"}]),
])
def test_ambiguous_inserts_and_conflicts_are_atomic(project, other, incoming):
    path, base = project
    call(path, other, revision=base)
    committed = path.read_bytes()
    with pytest.raises(core.RuiError, match="Neuere Version"):
        call(path, incoming, revision=base, merge=True)
    assert path.read_bytes() == committed


@pytest.mark.parametrize("enabled", [False, True])
def test_no_rebase_without_verified_base(project, enabled):
    path, base = project
    call(path, [layer("other")], revision=base)
    committed = path.read_bytes()
    if enabled:
        (canvas.snapshots(path) / base).write_bytes(committed)  # Incorrect hash, no trusted ancestor.
    with pytest.raises(core.RuiError, match="Neuere Version"):
        call(path, [layer("ours")], revision=base, merge=enabled)
    assert path.read_bytes() == committed


def test_retry_stops_after_three_races_and_replays_original_request():
    attempts = []

    @workbook.retry_merge
    def simulated(data, **kw):
        attempts.append(data["ops"][0]["id"])
        data["ops"][0]["id"] = "mutated"
        raise workbook.CommitRace("zwischenzeitlich")

    original = {"ops":[layer("first")], "merge":True, "revision":"a"*64}
    with pytest.raises(workbook.CommitRace):
        simulated(original)
    assert attempts == ["first"] * 4 and original["ops"][0]["id"] == "first"


def _worker_start(root, barrier):
    # Spawned interpreters get their own MCP session, process lock and history.
    # Both use the same real file and the same on-disk commit lock.
    core.approved_projects = lambda: [root]
    core.OUT_DIR = str(Path(root) / "out")
    core.live = lambda *a, **kw: None
    production_lock = canvas.commit_lock
    first = True

    @contextmanager
    def synchronised(path):
        nonlocal first
        if first:
            first = False
            # Both callers have read and validated the original document.
            barrier.wait(timeout=25)
        with production_lock(path):
            yield

    canvas.commit_lock = synchronised


def _worker_call(path, ops, revision, merge):
    try:
        answer = call(path, ops, revision=revision, merge=merge, thread=ops[0]["id"])
    except core.RuiError as error:
        return os.getpid(), {"conflict":str(error)}
    return os.getpid(), answer


@pytest.mark.parametrize("scenario", ["different", "same", "parent", "strict"])
def test_independent_mcp_processes_compete_for_the_same_revision(project, scenario):
    path, base = project
    batches = [branch("first"), branch("second")]
    if scenario == "same":
        batches = [branch("first","common"), branch("second","common")]
    elif scenario == "parent":
        batches[1] = [{"op":"move", "id":"slot", "dx":13}]
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    with ProcessPoolExecutor(max_workers=2, mp_context=context, initializer=_worker_start,
                             initargs=(str(path.parent),barrier)) as pool:
        futures = [pool.submit(_worker_call, path, ops, base, scenario != "strict") for ops in batches]
        outcomes = [f.result(timeout=45) for f in futures]
    assert outcomes[0][0] != outcomes[1][0]
    answers = [answer for _, answer in outcomes]
    winners = [r for r in answers if r.get("written")]
    rejected = [r["conflict"] for r in answers if "conflict" in r]
    head = canvas.digest(path.read_bytes())
    index = nodes(path)
    assert "kept" in index
    if scenario == "different":
        assert len(winners) == 2 and not rejected
        assert {r["previous"] for r in winners} == {base, next(r["revision"] for r in winners if r["revision"] != head)}
        assert_branch(index, "first")
        assert_branch(index, "second")
    else:
        assert len(winners) == len(rejected) == 1
        assert winners[0]["revision"] == head
        assert winners[0]["previous"] == base
        assert ("zwischenzeitlich" if scenario == "strict" else "Neuere Version") in rejected[0]
        winner = "first" if answers[0].get("written") else "second"
        if scenario == "parent" and winner == "second":
            assert index["slot"]["properties"]["Position"]["value"][1] == 21
            assert "first-panel" not in index
        else:
            assert_branch(index, winner, "common" if scenario == "same" else None)
            loser = "first" if winner == "second" else "second"
            assert loser + "-caption" not in index and loser + "-sibling" not in index

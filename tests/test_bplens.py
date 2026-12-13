import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bplens import load_blueprint, to_dict, to_text
from bplens.api import BlueprintError, unified_diff
from bplens.cli import main
from bplens.mcp_server import _handle

HERE = Path(__file__).parent
FIXTURES = sorted((HERE / "fixtures").glob("*.uasset"))


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_snapshot(path):
    expected = (HERE / "expected" / (path.stem + ".txt")).read_text(encoding="utf-8")
    assert to_text(str(path)) == expected


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_all_pins_decoded(path):
    bp = load_blueprint(str(path))
    assert bp.warnings == []
    for g in bp.graphs:
        for n in g.nodes:
            if n.cls != "EdGraphNode_Comment":
                assert n.pins_ok, f"{g.name}/{n.name}"


def test_engine_versions_agree():
    # The same empty Blueprint saved by four engine versions reads the same.
    texts = {to_text(str(p)) for p in FIXTURES if p.stem.startswith("BP_Actor_Empty")}
    assert len(texts) == 1


def test_logic_is_decoded():
    text = to_text(str(HERE / "fixtures" / "BP_DecoderTest_UE427.uasset"))
    assert "on BeginPlay():" in text
    assert "Delay(Duration=0.5)" in text
    assert "ForEachLoop(Array=IntArray):" in text
    assert "if LeftAxis >= AxisThreshold:" in text
    assert "DoOnce#4.Reset()" in text


def test_ue55_function_with_return():
    text = to_text(str(HERE / "fixtures" / "Helm_BP_UE55.uasset"))
    assert "function GetSteeringAngle() -> (SteeringAngle: float):" in text
    assert "return SteeringAngle=((WinchConstraintInstance.GetRotationAlpha() * 2.0) - 1.0)" in text


def test_json_has_wires():
    d = to_dict(load_blueprint(str(HERE / "fixtures" / "Helm_BP_UE55.uasset")))
    assert d["name"] == "Helm_BP" and d["parent"] == "Actor"
    links = [p.get("links") for g in d["graphs"] for n in g["nodes"] for p in n["pins"] if p.get("links")]
    assert links
    json.dumps(d)


def test_not_a_blueprint(tmp_path):
    f = tmp_path / "x.uasset"
    f.write_bytes(b"hello world" * 10)
    with pytest.raises(BlueprintError):
        to_text(str(f))


def test_cli_diff_identical(capsys):
    a = str(HERE / "fixtures" / "BP_Actor_Empty_UE427.uasset")
    b = str(HERE / "fixtures" / "BP_Actor_Empty_UE57.uasset")
    assert main(["diff", a, b]) == 0


def test_cli_diff_changes(capsys):
    a = str(HERE / "fixtures" / "BP_Actor_Empty_UE57.uasset")
    b = str(HERE / "fixtures" / "Helm_BP_UE55.uasset")
    assert main(["diff", a, b]) == 1
    out = capsys.readouterr().out
    assert "+function GetSteeringAngle" in out


def test_textconv_never_fails(tmp_path, capsys):
    f = tmp_path / "Mesh.uasset"
    f.write_bytes(b"\x00" * 64)
    assert main(["textconv", str(f)]) == 0
    assert "binary asset" in capsys.readouterr().out


def test_mcp_tools():
    init = _handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["serverInfo"]["name"] == "bplens"
    tools = _handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} >= {"read_blueprint", "search_blueprints", "diff_blueprint"}
    res = _handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "read_blueprint", "arguments": {"path": str(HERE / "fixtures" / "Helm_BP_UE55.uasset")}}})
    assert "GetSteeringAngle" in res["result"]["content"][0]["text"]
    res = _handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
        "name": "search_blueprints", "arguments": {"directory": str(HERE / "fixtures"), "query": "delay"}}})
    assert "BP_DecoderTest" in res["result"]["content"][0]["text"]
    assert _handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_mcp_stdio():
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    p = subprocess.run([sys.executable, "-m", "bplens", "mcp"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, timeout=30)
    lines = [json.loads(x) for x in p.stdout.splitlines()]
    assert [x["id"] for x in lines] == [1, 2]


def test_git_textconv_roundtrip(tmp_path):
    if subprocess.run(["git", "--version"], capture_output=True).returncode != 0:
        pytest.skip("git not installed")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    run = lambda *a: subprocess.run(a, cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
    run("git", "init", "-q")
    target = tmp_path / "BP.uasset"
    target.write_bytes((HERE / "fixtures" / "BP_Actor_Empty_UE57.uasset").read_bytes())
    run("git", "add", ".")
    run("git", "commit", "-qm", "one")
    target.write_bytes((HERE / "fixtures" / "Helm_BP_UE55.uasset").read_bytes())
    run("git", "add", ".")
    run("git", "commit", "-qm", "two")
    out = subprocess.run([sys.executable, "-m", "bplens", "changed", "--base", "HEAD~1"], cwd=tmp_path,
                         capture_output=True, text=True, env=env)
    assert "+function GetSteeringAngle" in out.stdout
    assert "BP.uasset" in out.stdout


def test_demo_runs(capsys):
    assert main(["demo", "--color", "never"]) == 0
    out = capsys.readouterr().out
    assert '+  Delay(Duration=2.5)' in out and "\x1b[" not in out


def test_color_output(capsys):
    assert main(["show", "--color", "always", str(HERE / "fixtures" / "Helm_BP_UE55.uasset")]) == 0
    assert "\x1b[" in capsys.readouterr().out


def test_no_args_prints_quickstart(capsys):
    assert main([]) == 0
    assert "bplens demo" in capsys.readouterr().out


def test_cli_search(capsys):
    assert main(["search", str(HERE / "fixtures"), "DoOnce", "--color", "never"]) == 0
    out = capsys.readouterr().out
    assert "BP_DecoderTest_UE427.uasset [" in out and "DoOnce" in out
    assert main(["search", str(HERE / "fixtures"), "no-such-thing-xyz"]) == 1


def test_cli_graph_filter(capsys):
    path = str(HERE / "fixtures" / "BP_DecoderTest_UE427.uasset")
    assert main([path, "--graph", "eventgraph", "--color", "never"]) == 0
    out = capsys.readouterr().out
    assert "=== Event Graph" in out and "=== Function" not in out


def test_color_flag_before_file(capsys):
    path = str(HERE / "fixtures" / "BP_Actor_Empty_UE54.uasset")
    assert main(["--color", "never", path]) == 0
    assert "\033[" not in capsys.readouterr().out


def test_anim_blueprint_state_machines():
    text = to_text(str(HERE / "fixtures" / "ABP_Player_UE52.uasset"))
    assert "=== Anim Graph: AnimGraph ===" in text
    assert "state machine Locomotion:" in text
    assert "entry -> Idle" in text
    assert "    state Walk / Run:\n      BlendSpacePlayer(BlendSpace=BS_WalkRun, Speed=GroundSpeed)" in text
    assert "Walk / Run -> Idle when !ShouldMove  [blend=0.3s]" in text
    assert "Jump -> Fall Loop when animation finishes" in text
    assert "alias To Injured (from Walk / Run, Idle)" in text
    assert "cached pose 'Main States' =" in text
    assert "Slot(SlotName=UpperBody)" in text
    # States and transitions are printed inside the anim graph, not as empty graphs of their own.
    assert "=== Collapsed Graph" not in text
    assert "(empty)" not in text


def test_event_graph_details():
    text = to_text(str(HERE / "fixtures" / "BP_Enemy_UE52.uasset"))
    # Select on a bool reads as a conditional expression.
    assert "ScaleValue=(isMovingRight? ? 1.0 : -1.0)" in text
    # Split struct pins read as fields, and K2_ prefixes are dropped.
    assert "isMovingRight? = (GetActorRotation().Yaw == 0)" in text
    assert "SetActorRotation(NewRotation.Yaw=" in text
    # Component events and delegate bindings name their target.
    assert "on collisionApplyDamage.OnComponentBeginOverlap(" in text
    assert "Bind CapsuleComponent.OnComponentHit(Event=onHitComponent)" in text


def test_git_lfs_pointer_is_explained(tmp_path):
    p = tmp_path / "BP_Pointer.uasset"
    p.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 12\n")
    with pytest.raises(BlueprintError, match="git lfs pull"):
        load_blueprint(str(p))


def test_old_string_pin_type():
    # Engines before 4.19 save FEdGraphPinType with string categories.
    from bplens.properties import _read_string_pin_type
    from bplens.reader import Reader

    def fstr(s):
        b = s.encode() + b"\0"
        return len(b).to_bytes(4, "little") + b

    data = fstr("float") + fstr("") + b"\0" * 4 + (1).to_bytes(4, "little") + b"\0" * 8 \
        + b"\0" * 28 + b"\0" * 4
    t = _read_string_pin_type(Reader(data, 0, ["None"]), len(data))
    assert t is not None and t.category == "float" and t.container == 1

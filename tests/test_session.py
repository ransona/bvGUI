import json
from unittest.mock import Mock

import pytest

from bvgui import experiment as app
from bvgui import network
from bvgui.protocol import Experiment, Feature, Stim, read_mat
from bvgui.rig import Rig


@pytest.fixture
def session(monkeypatch, tmp_path):
    cfg = app.Config("ar-lab-tl2")
    cfg.remote = tmp_path
    cfg.python = ""
    cfg.opto = None
    s = app.Session(cfg)
    s.events = []

    class FakeRig(Rig):
        def __init__(self, host):
            pass

        def send(self, *args):
            s.events.append(args)

        def receive(self, cancel):
            s.events.append(("receive",))

        def close(self):
            s.events.append(("close",))

    monkeypatch.setattr(app, "Rig", FakeRig)
    monkeypatch.setattr(
        network, "command", lambda host, msg: s.events.append(("command", msg))
    )
    monkeypatch.setattr(
        network, "udp", Mock(side_effect=AssertionError("Unexpected network access"))
    )
    monkeypatch.setattr(
        app.time, "sleep", lambda delay: s.events.append(("sleep", delay))
    )
    monkeypatch.setattr(s.abort, "wait", lambda delay: s.events.append(("wait", delay)))
    return s


def run(s, stims, enabled=()):
    s.run(
        Experiment(stims, seqreps="1"),
        "ESAB123",
        "adamranson",
        "desc",
        "name",
        False,
        "4",
        enabled,
    )


def test_run(session):
    s = session
    s.daq = lambda name, start: s.events.append((name, start))
    run(
        s,
        [Stim([Feature("movie", {"name": r"D:\a\video"}), Feature("grating", {})])],
        s.config.devices,
    )
    s.sync()
    s.finish(s.lines, "d", False)
    assert [x[0] for x in s.events] == [
        "command",
        "clear",
        "experiment",
        "sleep",
        "close",
        *s.config.devices,
        "wait",
        "wait",
        "dataset",
        "wait",
        "clear",
        "experiment",
        "video",
        "gratings",
        "resource",
        "preload",
        "sleep",
        "start",
        "receive",
        "wait",
        "clear",
        "experiment",
        "close",
        "sleep",
        *reversed(s.config.devices),
        "command",
    ]
    assert [x[1] for x in s.events if x[0] in ("sleep", "wait")] == [
        1,
        4,
        3,
        2,
        5,
        1,
        10,
    ]
    assert ("resource", "s", r"D:\a\video") in s.events
    assert next(x for x in s.events if x[0] == "video")[-3] == "video"
    assert (s.log_path.parent / "deleteme").exists()
    assert "adamranson" in s.log_path.read_text()
    meta = json.loads(next(s.log_path.parent.glob("*metadata.json")).read_text())
    assert meta["animalID"] == "ESAB123" and meta["stim_filename"] == "name"


@pytest.mark.parametrize("animal", ["test", "ESAB12", "ESAb123", "../"])
def test_validate(animal):
    with pytest.raises(ValueError):
        app.validate_animal(animal)


def test_failure_rollback(session):
    s = session

    def device(name, start):
        s.events.append((name, start))
        if name == "daq03_SI2":
            raise TimeoutError()

    s.daq = device
    run(s, [Stim()], ["daq00_TL", "daq02_SI1", "daq03_SI2"])
    assert s.start_failed and s.events[-2:] == [
        ("daq02_SI1", False),
        ("daq00_TL", False),
    ]
    s.finish(s.lines, "cancelled", False)
    assert "Error starting" in s.log_path.read_text()


def test_abort(session):
    s = session
    orig = s.trial

    def trial(*args):
        orig(*args)
        s.abort.set()

    s.trial = trial
    run(s, [Stim(), Stim()])
    raw = read_mat(next(s.log_path.parent.glob("*stim.mat")), "expDat")
    assert raw.stimOrder == 1 and raw.itiSeq == 1
    assert s.events[-1] == ("sleep", 10)


@pytest.mark.parametrize("go", ["0", "1"])
def test_behavior(session, go, monkeypatch):
    s = session
    udp = Mock()
    monkeypatch.setattr(network, "udp", udp)
    behavior = Feature(
        "go_nogo",
        {
            "go": go,
            "suppress_duration": "1",
            "response_start": "2",
            "response_duration": "3",
            "lick_threshold": "4",
        },
    )
    run(s, [Stim([Feature("opto", {"enable": "1", "opto_command": "abc"}), behavior])])
    udp.assert_called_once_with(("158.109.210.169", 8888), b"abc", 5)
    assert ("pulseValve",) in s.events if go == "1" else ("pulseValve",) not in s.events
    assert ("go" if go == "1" else "nogo", "fffi", 1, 2, 3, 4) in s.events
    assert ("success",) in s.events
    s.events.clear()
    s.test(Experiment([Stim([behavior])]), 1, "TEST")
    assert ("start",) in s.events and ("success",) not in s.events


def test_opto(session, monkeypatch):
    s = session
    s.config.opto = ("localhost", 1813)
    calls = []

    def reply(target, payload, timeout):
        calls.append(payload)
        return dict(payload, status="ready", idle=True)

    monkeypatch.setattr(network, "rpc", reply)
    stim = Stim([Feature("opto_2p", {"schema_name": "test", "seq_num": "1"})], 2)
    run(s, [stim])
    assert [p["action"] for p in calls] == [
        "update_experiment_params",
        "prep_patterns",
        "start_trial",
        "check_idle",
        "start_trial",
        "check_idle",
    ]
    assert [calls[i]["trial_index"] for i in [2, 4]] == [0, 1]
    assert json.loads(next(s.log_path.parent.glob("*params.json")).read_text())[
        "trial_condition_indices"
    ] == [0, 0]
    assert (
        "gratings",
        "[fffff][ffffff][ff]",
        0,
        1,
        1,
        0,
        0,
        0,
        1,
        0,
        0.01,
        0,
        1,
        0,
        0.1,
    ) in s.events
    calls.clear()
    s.test(Experiment([Stim(), stim]), 2, "TEST")
    assert (
        calls[0]["trial_condition_indices"] == [0]
        and calls[0]["stimulus_conditions"][0]["stimulus_id"] == 2
    )
    assert s.exp_id.endswith("_STIMTEST")
    s.opto.trigger(stim.opto())
    s.opto.abort()
    assert [p["action"] for p in calls[-2:]] == [
        "trigger_photo_stim",
        "abort_photo_stim",
    ]


def test_raster(session, monkeypatch):
    s = session

    def reply(target, payload, timeout):
        s.events.append((payload["action"],))
        return dict(
            payload,
            status="ready",
            duration_s=0.2,
            idle=True,
            raster={"completed": True},
        )

    monkeypatch.setattr(network, "rpc", reply)
    run(
        s,
        [
            Stim(
                [
                    Feature(
                        "opto_raster",
                        {"schema_name": "s", "pattern_name": "p", "common_schema": "0"},
                    )
                ]
            )
        ],
    )
    events = [e[0] for e in s.events]
    i = events.index("preload")
    assert events[i : i + 7] == [
        "preload",
        "sleep",
        "raster_stimulus",
        "start",
        "receive",
        "raster_status",
        "raster_stop",
    ]


def test_vr(session):
    run(
        session,
        [
            Stim(
                [
                    Feature(
                        "vr",
                        {
                            "vr_command": "t.wall=Wall.Left; rig.tile(t); c.length=9; rig.corridor(c);"
                        },
                    )
                ]
            )
        ],
    )
    assert ("tile", "iffs", 0, 0, 1, "Transparent") in session.events
    assert ("corridor", "ffffff", 9, 1, 1, 0, 0, 0) in session.events


def test_timeline_integration(session, monkeypatch):
    import runpy
    import threading

    import numpy as np

    session.config.python = "python"
    session.config.hash_script = "check.py"
    hash_run = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(app.subprocess, "run", hash_run)
    task = Mock()
    ready = threading.Event()

    def read(**kwargs):
        ready.set()
        session.timeline.done.wait(1)
        return np.ones((6, 1000))

    task.read.side_effect = read
    session.timeline.factory = lambda: task
    session.abort.wait = lambda delay: ready.wait(1)
    run(session, [Stim()], ["daq00_TL"])
    path = session.log_path.parent / f"{session.exp_id}_Timeline.py"
    output = runpy.run_path(str(path))
    assert output["expID"] == session.exp_id
    assert output["daqData"].shape == (1000, 6)
    session.finish(session.lines, "ok", False)
    assert hash_run.call_args.args[0] == [
        "python",
        "check.py",
        str(path.parent),
        "nas",
        "False",
    ]


def test_raster_failure(monkeypatch):
    calls = []

    def reply(target, payload, timeout):
        calls.append(payload["action"])
        return {"request_id": "bad", "duration_s": 0.2}

    monkeypatch.setattr(network, "rpc", reply)
    params = {"schema_name": "s", "pattern_name": "p", "common_schema": "1"}
    with pytest.raises(RuntimeError), network.raster(params, "", lambda: False, print):
        pass
    assert calls == ["raster_stimulus", "raster_stop"]
    with (
        pytest.raises(ValueError),
        network.raster(dict(params, duration="1"), "", lambda: False, print),
    ):
        pass


def test_custom_launchers(session, tmp_path):
    from bvgui.launchers import discover

    for folder in ("daqStart", "daqStop"):
        (tmp_path / folder).mkdir()
    for name in ("daq05_B", "daq04_A"):
        (tmp_path / "daqStart" / f"{name}_start.py").write_text("""
def start(device):
    device.state["id"] = device.exp_id
    device.session.events.append(("launch",device.name))
    # A running session retains its original stop callback.
    (device.session.config.folder/"daqStop"/f"{device.name}_stop.py").write_text("raise RuntimeError()")
""")
        (tmp_path / "daqStop" / f"{name}_stop.py").write_text("""
def stop(device):
    assert device.state["id"] == device.exp_id
    device.session.events.append(("release",device.name))
""")
    cfg = session.config
    cfg.folder = tmp_path
    cfg.devices = discover(tmp_path, {})
    assert list(cfg.devices) == ["daq00_TL", "daq04_A", "daq05_B"]
    run(session, [Stim()], ["daq04_A", "daq05_B"])
    assert [event for event in session.events if event[0] in ("launch", "release")] == [
        ("launch", "daq04_A"),
        ("launch", "daq05_B"),
        ("release", "daq05_B"),
        ("release", "daq04_A"),
    ]
    assert not session.errors


def test_preflight_before_hardware(session, tmp_path):
    session.config.folder = tmp_path
    with pytest.raises(FileNotFoundError):
        run(session, [Stim()], ["daq00_TL", "daq01_EYEPY"])
    assert not session.events
    (tmp_path / "trial_gate.py").write_text("def ready(frame,index,stim):return True")
    with pytest.raises(ValueError, match="requires daq00_TL"):
        run(session, [Stim()])
    assert not session.events


def test_live_trial_gate(session, tmp_path):
    import threading

    import numpy as np

    session.config.folder = tmp_path
    (tmp_path / "trial_gate.py").write_text("""
def ready(frame, index, stimulus_id):
    assert index == 0 and stimulus_id == 1
    return frame.channel("EPhys1")[-1] == 2
""")
    first_checked = threading.Event()
    calls = []
    task = Mock()

    def read(**kwargs):
        calls.append(1)
        if len(calls) == 2:
            assert first_checked.wait(2)
        elif len(calls) > 2:
            session.timeline.done.wait(2)
        return np.full((6, 1000), len(calls), float)

    task.read.side_effect = read
    session.timeline.factory = lambda: task
    seen = []

    def pause(seconds):
        if seconds == 0.05 and session.timeline.latest() is not None:
            assert ("start",) not in session.events
            if seen:
                first_checked.set()
        return threading.Event().wait(0.001)

    session.abort.wait = pause
    original = session.wait_for_trial

    def check(index, stim):
        predicate = session.trial_ready

        def ready(frame, *args):
            seen.append(frame)
            return predicate(frame, *args)

        session.trial_ready = ready
        return original(index, stim)

    session.wait_for_trial = check
    run(session, [Stim()], ["daq00_TL"])
    assert not session.errors
    assert [f.sample_count for f in seen] == [1000, 2000]
    assert seen[0].samples.shape == (1000, 6)
    assert seen[1].samples.shape == (2000, 6)
    assert seen[1].rate == 1000
    with pytest.raises(ValueError):
        seen[0].samples[0, 0] = 10
    assert ("start",) in session.events
    task.stop.assert_called_once()


def test_gate_abort_and_stale(session):
    import time

    session.trial_ready = lambda *_: False
    session.timeline.latest = Mock(return_value=Mock(received_at=time.monotonic() - 5))
    with pytest.raises(TimeoutError):
        session.wait_for_trial(0, 1)
    session.abort.set()
    assert not session.wait_for_trial(0, 1)

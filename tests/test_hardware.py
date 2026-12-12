import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import runpy
import socket
import struct
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import numpy as np
import pytest

from bvgui import helpers, network, udpqml
from bvgui import timeline as tl
from bvgui.experiment import Config, Session
from bvgui.gui import LAYOUT, Q, Window
from bvgui.rig import Rig, decode, encode, harpread


def test_timeline(tmp_path, monkeypatch):
    task = Mock()
    rec = tl.Timeline(tmp_path, lambda: task)
    data = np.arange(36000, dtype=float).reshape(6000, 6)
    data[:, 4] = np.sin(2 * np.pi * 8 * np.arange(6000) / 1000)
    task.read.side_effect = [chunk.T for chunk in np.split(data, 6)]
    monkeypatch.setattr(tl, "LIMIT", 6000)
    monkeypatch.setattr(tl, "DRAIN_SECONDS", 0)
    path = rec.start(debug=True)
    assert rec.done.wait(5)
    rec.stop()
    task.stop.assert_called_once()
    task.close.assert_called_once()
    assert path.suffix == ".py" and not list(tmp_path.rglob("*.mat"))
    session = runpy.run_path(str(path))["timelineSession"]
    np.testing.assert_array_equal(session["daqData"], data)
    np.testing.assert_allclose(session["time"], np.arange(1, 6001) / 1000)
    assert session["chNames"] == [
        "MicroscopeFrames",
        "Photodiode",
        "EyeCamera",
        "Bonvision",
        "EPhys1",
        "EPhys2",
    ]
    assert session["expID"].endswith("_01_TEST") and tl.new_exp_id(
        root=tmp_path
    ).endswith("_02_TEST")
    values, freq, amp, delta, theta, _ratio = rec.analysis
    assert freq[amp.argmax()] == 8 and amp.max() == pytest.approx(1) and theta > delta
    np.testing.assert_allclose(values, data[2000:4000, 4])
    np.testing.assert_equal(rec.debug_data, data[:4001])
    with pytest.raises(FileExistsError):
        rec.start(session["expID"])


def test_daq_config(monkeypatch):
    import nidaqmx
    from nidaqmx.constants import AcquisitionType, TerminalConfiguration

    task = Mock()
    monkeypatch.setattr(nidaqmx, "Task", lambda: task)
    assert tl.ni_task() is task
    calls = task.ai_channels.add_ai_voltage_chan.call_args_list
    assert [c.args[0] for c in calls] == [f"Dev1/ai{i}" for i in [0, 4, 1, 5, 2, 3]]
    assert all(
        c.kwargs
        == {"terminal_config": TerminalConfiguration.RSE, "min_val": -10, "max_val": 10}
        for c in calls[:4]
    )
    assert not calls[-1].kwargs and not calls[-2].kwargs
    task.timing.cfg_samp_clk_timing.assert_called_once_with(
        1000, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=1000
    )


def test_hardware_error(tmp_path):
    task = Mock()
    task.read.side_effect = TimeoutError("DAQ stalled")
    rec = tl.Timeline(tmp_path, lambda: task)
    path = rec.start()
    assert rec.done.wait(3)
    with pytest.raises(TimeoutError):
        rec.stop()
    assert runpy.run_path(str(path))["daqData"].shape == (0, 6)


def test_osc(tmp_path):
    rig = Rig.__new__(Rig)
    left, right = socket.socketpair()
    with left, right:
        rig.socket = left
        rig.gratings(angle=45)
        frame = right.recv(2048)
        assert frame[:4] == struct.pack(">I", len(frame) - 4)
        assert b",[fffff][ffffff][ff]" in frame
        assert decode(frame[4:])[:2] == ["/gratings", 45]
        payload = encode("/done", "ifs", 2, 0.5, "ok")
        right.sendall(struct.pack(">I", len(payload)) + payload)
        assert rig.receive(lambda: False) == ["/done", 2, 0.5, "ok"]
    p = tmp_path / "harp.bin"
    p.write_bytes(struct.pack("<BBBBBIHHB", 1, 12, 0, 0, 18, 3, 2, 500, 0))
    np.testing.assert_allclose(harpread(p), [[3.000064, 500]])


def test_udp():
    assert helpers.loopback()["reply_ok"]
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock,
        ThreadPoolExecutor(1) as pool,
    ):
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(3)
        job = pool.submit(udpqml.request, *sock.getsockname(), 0, "GOGO", "exp", 2)
        data, source = sock.recvfrom(65535)
        assert data[0] == 128
        request = udpqml.unpack_packet(data)
        assert request["messageData"] == "GOGO" and request["meta"] == ["exp"]
        sock.sendto(udpqml.packet("READY", confirm=True, confirm_id=5), source)
        ack = udpqml.unpack_packet(sock.recv(65535))
        assert ack["messageType"] == "OK" and ack["confirmID"] == 5
        job.result()


def test_machine_commands(monkeypatch):
    send = Mock()
    si = Mock()
    monkeypatch.setattr(network, "udp", send)
    monkeypatch.setattr(udpqml, "request", si)
    for n, address in [(1, "158.109.214.78"), (2, "158.109.211.62")]:
        s = Session(Config(f"ar-lab-tl{n}"))
        s.exp_id = "x"
        s.daq("daq01_EYEPY", True)
        send.assert_called_with((address, 1813), b"GOGO*x")
        s.daq("daq01_EYEPY", False)
        send.assert_called_with((address, 1813), b"STOP*x")
        s.daq("daq02_SI1", True)
        si.assert_called_with("158.109.214.227", 1813, 1814, "GOGO", "x", 30)
        s.daq("daq02_SI1", False)
        si.assert_called_with("158.109.214.227", 1813, 1814, "STOP", "x", 30)
    s.daq("daq03_SI2", True)
    si.assert_called_with("158.109.209.18", 1821, 1822, "GOGO", "x", 30)
    s.daq("daq03_SI2", False)
    si.assert_called_with("158.109.209.18", 1821, 1822, "STOP", "x", 10)


def test_layout(tmp_path, monkeypatch):
    app = Q.QApplication.instance() or Q.QApplication([])
    w = Window("ar-lab-tl2")
    assert len(LAYOUT["controls"]) == len([getattr(w, k) for k in LAYOUT["controls"]])
    assert w.RandomiseCheckBox.isChecked() and w.UITable_DAQs.rowCount() == 4
    w.ButtonAddStim.click()
    w.NewFeatureListBox.setCurrentRow(1)
    w.ButtonAddFeature.click()
    w.UITable.item(0, 0).setText("45")
    w.FeatCopyButton.click()
    assert w.exp.stims[0].features[1].params["x"] == "45"
    w.FeatureListBox.setCurrentRow(1)
    w.ButtonRemoveFeature.click()
    w.CopyButton.click()
    assert len(w.exp.stims) == 2
    w.ButtonRemoveStim.click()
    assert len(w.exp.stims) == 1
    file = str(tmp_path / "data.mat")
    monkeypatch.setattr(Q.QFileDialog, "getSaveFileName", lambda *a: (file, ""))
    monkeypatch.setattr(Q.QFileDialog, "getOpenFileName", lambda *a: (file, ""))
    w.SaveButton.click()
    w.NewButton.click()
    assert not w.exp.stims
    w.LoadButton.click()
    assert w.exp.stims[0].features[0].params["x"] == "45"
    w.close()
    app.processEvents()


def test_bonvision_and_json(monkeypatch):
    sender = Mock(
        side_effect=[b"\x00OK\x00\n", b"-1", b'noise\x00{"status":"ready"}\ntrailer']
    )
    monkeypatch.setattr(network, "udp", sender)
    network.command("localhost", "mkdir path")
    with pytest.raises(RuntimeError):
        network.command("localhost", "sync path")
    assert network.rpc(("localhost", 1), {"action": "status"}, 1) == {"status": "ready"}


def test_examples():
    rig = Mock()
    helpers.osc_test(rig)
    assert rig.receive.call_count == 5
    rig.reset_mock()
    helpers.vr_example(rig)
    assert rig.tile.call_count == 15
    rig.reset_mock()
    helpers.test2(rig)
    assert rig.tile.call_count == 20


def test_analysis_figures():
    from matplotlib.figure import Figure

    from bvgui.analysis import draw_analysis

    data = np.ones((5000, 6))
    figure = Figure()
    tl.draw_debug(figure, data)
    assert len(figure.axes) == 6
    draw_analysis(figure, tl.spectrum(data, 1000))
    assert len(figure.axes) == 5


def test_gui_callbacks(tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest

    from bvgui.gui import QtGui

    app = Q.QApplication.instance() or Q.QApplication([])
    w = Window("ar-lab-tl1")
    assert len(LAYOUT["controls"]) == 52
    assert sum(len(c.get("callbacks", {})) for c in LAYOUT["controls"].values()) == 24
    w.config.path = tmp_path / "settings.ini"
    w.BVServerEditField.setText("localhost")
    w.SavesettingsButton.click()
    assert "bv_server = localhost" in w.config.path.read_text()
    schema = tmp_path / "schema.yaml"
    schema.write_text("sequences: {a: {}, b: {}}")
    monkeypatch.setattr(Q.QFileDialog, "getOpenFileName", lambda *a: (str(schema), ""))
    w.ImportSchemaButton.click()
    assert len(w.exp.stims) == 2
    w.StimulusListBox.setCurrentRow(0)
    w.RepsEditField.selectAll()
    QTest.keyClicks(w.RepsEditField, "3")
    QTest.keyClicks(w.VariablesEditField, "x=5")
    w.VariablesEditField.editingFinished.emit()
    assert w.exp.vars == "x=5" and w.exp.stims[0].reps == 3
    monkeypatch.setattr(Q.QInputDialog, "getInt", lambda *a: (1, True))
    texts = iter(["1", "seq_num", "2:4"])
    monkeypatch.setattr(Q.QInputDialog, "getText", lambda *a: (next(texts), True))
    monkeypatch.setattr(Q.QMessageBox, "question", lambda *a: Q.QMessageBox.No)
    w.BuildSetButton.click()
    assert len(w.exp.stims) == 5
    w.StimulusListBox.setCurrentRow(1)
    test = Mock()
    monkeypatch.setattr(Session, "test", test)
    w.TestStimBtn.click()
    assert test.call_args.args[1:] == (2, "TEST") and w.TestStimBtn.text() == "Test"

    def run(session, exp, animal, user, *rest):
        session.exp_id = "example"
        session.log_path = tmp_path / "exp_log.txt"
        session.lines = [animal, user, ""]

    monkeypatch.setattr(Session, "run", run)
    monkeypatch.setattr(Session, "sync", Mock())
    w.config.python = ""

    def choose_user():
        dlg = app.activeModalWidget()
        dlg.findChild(Q.QComboBox).setCurrentIndex(1)
        dlg.findChild(Q.QDialogButtonBox).button(Q.QDialogButtonBox.Ok).click()

    QTimer.singleShot(0, choose_user)
    with monkeypatch.context() as m:
        m.setattr(w, "final_comment", lambda: ("saved", False))
        w.RunButton.click()
    assert w.last_log.read_text().startswith("TEST\nadamranson\nsaved")
    browser = Mock()
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", browser)
    w.LogButton.click()
    browser.assert_called_once()
    w.busy = True
    w.RunButton.click()
    assert w.session.abort.is_set()
    w.busy = False
    w.ResetButton.click()
    assert not w.session.abort.is_set() and w.RunButton.isEnabled()
    w.Rewardv1Button.click()
    QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
    assert w.final_comment() == ("", False)
    w.close()
    assert helpers.legacy_loopback(0, 0)["reply_ok"]


def test_gui_plots_while_recording(tmp_path):
    import threading

    app = Q.QApplication.instance() or Q.QApplication([])
    w = Window("ar-lab-tl1")
    w.config.remote = tmp_path
    w.session = Session(w.config)
    recorder = w.session.timeline
    task = Mock()
    plotted = threading.Event()
    calls = 0

    def read(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 6:
            plotted.set()
            recorder.done.wait(5)
        data = np.zeros((6, 1000))
        data[4] = np.sin(2 * np.pi * 8 * np.arange(1000) / 1000)
        return data

    task.read.side_effect = read
    recorder.factory = lambda: task
    path = recorder.start()
    try:
        assert plotted.wait(2)
        assert not path.exists()
        w.poll()
        assert w.previous is recorder.latest().analysis
        assert len(w.plot.figure.axes) == 5
        assert recorder.latest().samples.shape == (5000, 6)
        assert not recorder.done.is_set()
    finally:
        recorder.stop()
        w.close()
        app.processEvents()
    assert path.exists()

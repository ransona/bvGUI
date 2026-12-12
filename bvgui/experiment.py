"""RunButtonPushed and TestStimBtnButtonPushed from bvGUI.mlapp."""

import configparser
import json
import logging
import os
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path, PureWindowsPath

from . import launchers, network
from .protocol import iti_sequence, number
from .rig import Rig, vr_commands
from .timeline import REMOTE, Timeline, new_exp_id

ROOT = Path(__file__).resolve().parents[1]


class Config:
    def __init__(self, machine=None):
        machine = (
            machine or os.getenv("COMPUTERNAME") or os.getenv("HOSTNAME") or "default"
        )
        self.folder = ROOT / "configs" / machine.strip().lower()
        self.path = self.folder / "bvGUI.ini"
        self.ini = configparser.ConfigParser(interpolation=None)
        self.ini.optionxform = str
        with self.path.open(encoding="utf-8-sig") as file:
            self.ini.read_file(file)

        def resolve(key, default=""):
            value = self.ini.get("paths", key, fallback=default).strip() or default
            if value and not (
                PureWindowsPath(value).is_absolute() or value.startswith("/")
            ):
                return str(ROOT / value)
            return value

        self.local = resolve("local_save_root", r"c:\local_repository").replace(
            "\\", "/"
        )
        self.remote = Path(resolve("remote_save_root", str(REMOTE)))
        self.python = resolve("python_exe")
        self.hash_script = resolve("hash_script")
        self.server = self.ini.get("settings", "bv_server", fallback="127.0.0.1")
        host = self.ini.get("network", "opto_2p_listener", fallback="")
        port = self.ini.get("network", "opto_2p_port", fallback="")
        self.opto = (
            (host, int(port)) if host and port.isdigit() and int(port) > 0 else None
        )
        if not self.ini.has_section("daq"):
            self.ini.add_section("daq")
        self.devices = launchers.discover(self.folder, self.ini["daq"])

    def save(self):
        self.ini["settings"]["bv_server"] = self.server
        with self.path.open("w", encoding="utf-8") as file:
            self.ini.write(file)


def validate_animal(animal):
    if not re.fullmatch(r"TEST|ES[A-Z]{2}[0-9]{3}", animal):
        raise ValueError("Use TEST or an ID like ESAB123")


class Session:
    def __init__(self, config, log=print):
        self.config = config
        self.log = log
        self.timeline = Timeline(config.remote, log=log)
        self.abort = threading.Event()
        self.log_path = None
        self.errors = []
        self.started = []
        self.start_failed = False

        self.launchers = {}
        self.trial_ready = None

    def prepare_launchers(self, enabled):
        for name in self.config.devices:
            if name in enabled and name != launchers.TIMELINE:
                self.launchers[name] = launchers.Device.load(self, name)
        gate = self.config.folder / "trial_gate.py"
        if gate.is_file():
            if launchers.TIMELINE not in enabled:
                raise ValueError("trial_gate.py requires daq00_TL to be enabled")
            self.trial_ready = launchers.handler(gate, "ready")

    def daq(self, name, start):
        self.log(("Starting " if start else "Stopping ") + name)
        if name == launchers.TIMELINE:
            if start:
                self.timeline.start(self.exp_id)
            else:
                self.timeline.stop()
            return
        if name not in self.launchers:
            self.launchers[name] = launchers.Device.load(self, name)
        device = self.launchers[name]
        callback = device.start if start else device.stop
        if callback(device) is False:
            raise RuntimeError(f"{name} reported failure")

    def wait_for_trial(self, index, stimulus_id):
        """Check each fresh acquisition block before issuing any trial commands."""
        if self.trial_ready is None:
            return not self.abort.is_set()
        self.log(f"Waiting for Timeline before trial {index + 1}")
        previous = None
        since = time.monotonic()
        while not self.abort.is_set():
            if self.timeline.done.is_set() or self.timeline.error:
                raise RuntimeError(
                    "Timeline stopped while waiting for trial"
                ) from self.timeline.error
            frame = self.timeline.latest()
            timestamp = frame.received_at if frame is not None else since
            if time.monotonic() - timestamp > 3:
                raise TimeoutError("Timeline samples are stale")
            if frame is not previous:
                previous = frame
                if self.trial_ready(frame, index, stimulus_id):
                    if self.timeline.done.is_set() or time.monotonic() - timestamp > 3:
                        raise RuntimeError(
                            "Timeline no longer current after trial check"
                        )
                    return not self.abort.is_set()
            self.abort.wait(0.05)
        return False

    def error(self, exc):
        self.errors.append(str(exc))
        self.log(str(exc))

    def stop_devices(self):
        while self.started:
            try:
                self.daq(self.started.pop(), False)
            except Exception as exc:
                logging.getLogger(__name__).exception("DAQ stop failed")
                self.error(exc)

    def trial(self, rig, stim, index, mouse, pause, test):
        if self.opto.prepared:
            self.opto.request("start_trial", trial_index=index)
        if not test:
            rig.send("clear")
        rig.send("experiment", "s", self.exp_id)
        self.log(f"Starting trial {index + 1}")
        raster = behavior = vr = None
        resources = set()
        for f in stim.features:
            p = f.params
            if f.name == "opto_raster":
                if raster is not None:
                    raise ValueError("Only one opto_raster per trial")
                raster = p
            elif f.name == "grating":
                rig.gratings(**p)
            elif f.name == "movie":
                rig.video(**p)
                resources.add(p["name"])
            elif not test:
                if f.name == "go_nogo":
                    behavior = p
                elif f.name == "vr":
                    vr = p["vr_command"]
                elif f.name == "opto" and p["enable"] == "1":
                    try:
                        self.log(
                            str(
                                network.udp(
                                    ("158.109.210.169", 8888),
                                    p["opto_command"].encode(),
                                    5,
                                )
                            )
                        )
                    except OSError as exc:
                        self.log(str(exc))
        if (raster is not None or stim.opto()) and not any(
            f.name in ("movie", "grating", "go_nogo") for f in stim.features
        ):
            rig.gratings(
                width=1, height=1, contrast=0, freq=0.01, dcycle=1, duration=0.1
            )
        for resource in sorted(resources):
            rig.send("resource", "s", resource)
        rig.send("preload")
        time.sleep(float(pause) if resources else 0.5)
        with network.raster(raster, mouse, self.abort.is_set, self.log) as wait:
            if behavior:
                go = number(behavior["go"]) == 1
                if go:
                    rig.send("pulseValve")
                rig.send("success")
                rig.send(
                    "go" if go else "nogo",
                    "fffi",
                    *(
                        number(behavior[k])
                        for k in (
                            "suppress_duration",
                            "response_start",
                            "response_duration",
                            "lick_threshold",
                        )
                    ),
                )
            elif vr is not None:
                for method, args, kwargs in vr_commands(vr):
                    getattr(rig, method)(*args, **kwargs)
            else:
                rig.send("start")
            rig.receive(lambda: raster is not None and self.abort.is_set())
            if raster is not None and self.abort.is_set():
                return
            wait()
        if stim.opto() and (test or not self.abort.is_set()):
            self.opto.wait()

    def clear(self, test):
        rig = Rig(self.config.server)
        try:
            rig.reset()
            if not test:
                time.sleep(1)
        finally:
            rig.close()

    def test(self, exp, selected, mouse):
        self.exp_id = new_exp_id("STIMTEST", self.config.remote)
        self.clear(True)
        self.opto = network.Opto(self.config.opto, self.exp_id)
        rig = Rig(self.config.server)
        try:
            rig.send("dataset", "s", str(self.config.remote))
            resolved = exp.resolve(test=True)
            self.opto.prepare(resolved, [selected])
            self.trial(
                rig, resolved.stims[selected - 1], 0, mouse, exp.pauseafterpreload, True
            )
        finally:
            try:
                rig.reset()
            finally:
                rig.close()
                self.opto.abort()
        self.log("Stimulus complete")

    def run(self, exp, animal, user, description, filename, randomise, delay, enabled):
        validate_animal(animal)
        self.prepare_launchers(enabled)
        if not user.strip():
            raise ValueError("User required")
        cfg = self.config
        self.exp_id = new_exp_id(animal, cfg.remote)
        folder = cfg.remote / animal / self.exp_id
        self.log_path = folder / "exp_log.txt"
        self.local = f"{cfg.local}/{animal}/{self.exp_id}"
        self.log(f"Starting new experiment - {self.exp_id}")
        network.command(cfg.server, "mkdir " + self.local)
        now = datetime.now().astimezone()
        self.lines = [
            now.strftime("%d-%b-%Y %H:%M:%S"),
            self.exp_id,
            "User: " + user,
            description,
            "",
        ]
        meta = {
            "expID": self.exp_id,
            "animalID": animal,
            "user": user,
            "description": description,
            "stim_filename": filename,
            "remote_experiment_dir": str(folder),
            "created_at": now.strftime("%Y-%m-%d %H:%M:%S %z"),
        }
        (folder / f"{self.exp_id}_experiment_metadata.json").write_text(
            json.dumps(meta) + "\n", encoding="utf-8"
        )
        order = exp.sequence(randomise)
        self.clear(False)
        resolved = exp.resolve()
        self.opto = network.Opto(cfg.opto, self.exp_id)
        self.opto.prepare(resolved, order, folder)
        try:
            for name in cfg.devices:
                if name in enabled:
                    try:
                        self.daq(name, True)
                    except Exception as exc:
                        logging.getLogger(__name__).exception("DAQ start failed")
                        self.error(f"Error starting {name}: {exc}")
                        self.start_failed = True
                        return
                    self.started.append(name)
            intervals = iti_sequence(exp.iti, len(order))
            self.abort.wait(max(0, number(delay)))
            self.abort.wait(3)
            if order:
                rig = Rig(cfg.server)
                attempted = 0
                try:
                    rig.send("dataset", "s", cfg.local)
                    self.abort.wait(2)
                    for index, i in enumerate(order):
                        try:
                            if not self.wait_for_trial(index, i):
                                break
                            attempted = index + 1
                            self.trial(
                                rig,
                                resolved.stims[i - 1],
                                index,
                                animal,
                                exp.pauseafterpreload,
                                False,
                            )
                        except Exception as exc:
                            logging.getLogger(__name__).exception("Trial failed")
                            self.error(exc)
                            self.abort.set()
                        if self.abort.is_set():
                            break
                        self.abort.wait(intervals[index])
                finally:
                    try:
                        rig.reset()
                    finally:
                        rig.close()
                self.log("Post-experiment 10 second pause...")
                time.sleep(10)
                resolved.export(
                    folder, self.exp_id, order[:attempted], intervals[:attempted]
                )
        finally:
            self.stop_devices()
            try:
                self.opto.abort()
            except Exception as exc:
                logging.getLogger(__name__).exception(
                    "Photo stimulation cleanup failed"
                )
                self.error(exc)

    def sync(self):
        remote = self.log_path.parent.as_posix().replace("\\", "/")
        network.command(self.config.server, f"sync {self.local} {remote}")

    def finish(self, lines, comment, discard):
        folder = self.log_path.parent
        if discard or comment.strip().lower() == "d":
            (folder / "deleteme").touch()
        if lines and not lines[-1]:
            lines.pop()
        lines.extend(
            [
                comment,
                datetime.now().strftime("%d-%b-%Y %H:%M:%S"),
                "; ".join(self.errors),
            ]
        )
        self.log_path.write_bytes(("\r\n".join(lines) + "\r\n").encode())
        cfg = self.config
        if not self.start_failed and cfg.python and cfg.hash_script:
            result = subprocess.run(
                [cfg.python, cfg.hash_script, str(folder), "nas", "False"], check=False
            )
            self.log("Hashing complete" if not result.returncode else "Hashing error")

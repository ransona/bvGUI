"""Timeline-UAB acquisition. The generated module contains its own sample data."""

import argparse
import base64
import logging
import math
import threading
import time
import zlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .analysis import spectrum

CHANNELS = {
    "MicroscopeFrames": 0,
    "Photodiode": 4,
    "EyeCamera": 1,
    "Bonvision": 5,
    "EPhys1": 2,
    "EPhys2": 3,
}
RATE = 1000
LIMIT = 180 * 60 * RATE
DRAIN_SECONDS = 10
REMOTE = Path(r"\\AR-LAB-NAS1\DataServer\Remote_Repository")


def new_exp_id(animal="TEST", root=REMOTE):
    day = datetime.now().strftime("%Y-%m-%d")
    n = 1
    while True:
        exp_id = f"{day}_{n:02d}_{animal}"
        try:
            (root / animal / exp_id).mkdir(parents=True)
            return exp_id
        except FileExistsError:
            n += 1


def ni_task():
    import nidaqmx
    from nidaqmx.constants import AcquisitionType, TerminalConfiguration

    task = nidaqmx.Task()
    try:
        for index, channel in enumerate(CHANNELS.values()):
            options = (
                {
                    "min_val": -10,
                    "max_val": 10,
                    "terminal_config": TerminalConfiguration.RSE,
                }
                if index < 4
                else {}
            )
            task.ai_channels.add_ai_voltage_chan(f"Dev1/ai{channel}", **options)
        task.timing.cfg_samp_clk_timing(
            RATE, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=RATE
        )
        return task
    except Exception:
        task.close()
        raise


# Each compressed block is a comment, so the parser need not build a giant
# literal. Importing the module only requires NumPy and the standard library.
LOADER = """
import base64
import zlib
from pathlib import Path
import numpy as np

def blocks():
    with Path(__file__).open("rb") as stream:
        for line in stream:
            if line.startswith(b"#DATA "):
                raw = zlib.decompress(base64.b64decode(line[6:]))
                yield np.frombuffer(raw, dtype="<f8").reshape(-1, len(chNames))

daqData = np.empty((sample_count, len(chNames)), dtype=float)
position = 0
for block in blocks():
    daqData[position:position + len(block)] = block
    position += len(block)
if position != sample_count:
    raise ValueError("Incomplete Timeline recording")
time = np.arange(1, sample_count + 1) / acqRate
savePath = str(Path(__file__).resolve())
timelineSession = dict(expID=expID, savePath=savePath, acqRate=acqRate,
    chNames=chNames, startTime=startTime, endTime=endTime, acqSecs=acqSecs,
    daqData=daqData, time=time)
if __name__ == "__main__":
    print(expID, daqData.shape, chNames, acqRate, "Hz")
"""


@dataclass(frozen=True)
class LiveFrame:
    """One consistent, read-only view of the last five seconds of this recording."""

    sample_count: int
    received_at: float
    samples: np.ndarray
    analysis: tuple | None
    rate: int = RATE
    names: tuple[str, ...] = tuple(CHANNELS)

    def channel(self, name):
        return self.samples[:, self.names.index(name)]


class Timeline:
    def __init__(self, root=REMOTE, task_factory=ni_task, log=print):
        self.root = root
        self.factory = task_factory
        self.log = log
        self.thread = None
        self.done = threading.Event()
        self._lock = threading.Lock()
        self._latest = None
        self.error = self.debug_data = None

    def latest(self) -> LiveFrame | None:
        with self._lock:
            return self._latest

    @property
    def analysis(self):
        frame = self.latest()
        return frame.analysis if frame else None

    def start(self, exp_id=None, debug=False):
        if self.thread and self.thread.is_alive():
            self.stop()
        exp_id = exp_id or new_exp_id(root=self.root)
        if (
            any(c in exp_id for c in "/\\:")
            or len(exp_id.split("_", 2)) != 3
            or exp_id.split("_", 2)[2] in ("", ".", "..")
        ):
            raise ValueError("Expected yyyy-mm-dd_NN_animal")
        self.path = (
            self.root / exp_id.split("_", 2)[2] / exp_id / f"{exp_id}_Timeline.py"
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            raise FileExistsError(self.path)
        self.done.clear()
        with self._lock:
            self._latest = None
        self.error = self.debug_data = None
        self.count = 0
        self.task = self.factory()
        partial = self.path.with_suffix(".py.partial")
        try:
            self.file = partial.open("xb")
            self.task.start()
            self.start_time = datetime.now()
        except Exception:
            self.task.close()
            if getattr(self, "file", None) and not self.file.closed:
                self.file.close()
                partial.unlink()
            raise
        self.thread = threading.Thread(target=self._record, args=(exp_id, debug))
        self.thread.start()
        self.log("Timeline started")
        return self.path

    def _record(self, exp_id, debug):
        recent = deque(maxlen=5)
        try:
            while not self.done.is_set():
                chunk = np.asarray(
                    self.task.read(number_of_samples_per_channel=RATE, timeout=3),
                    dtype="<f8",
                ).T
                received_at = time.monotonic()
                if chunk.shape != (RATE, len(CHANNELS)):
                    raise ValueError(f"Bad DAQ shape {chunk.shape}")
                self.file.write(
                    b"#DATA "
                    + base64.b64encode(zlib.compress(chunk.tobytes(), 1))
                    + b"\n"
                )
                self.count += len(chunk)
                recent.append(chunk)
                if self.count >= LIMIT:
                    self.log("Timeline reached the three-hour limit")
                    break
                # Each published buffer has independent immutable backing storage.
                data = np.frombuffer(np.vstack(recent).tobytes(), dtype="<f8").reshape(
                    -1, len(CHANNELS)
                )
                if debug:
                    self.debug_data = data[: -RATE + 1]
                analysis = (
                    spectrum(data[:-RATE], RATE) if self.count >= 5 * RATE else None
                )
                if analysis:
                    for array in analysis[:3]:
                        array.setflags(write=False)
                frame = LiveFrame(self.count, received_at, data, analysis)
                with self._lock:
                    self._latest = frame
        except Exception as exc:
            logging.getLogger(__name__).exception("Timeline acquisition failed")
            self.error = exc
            self.log(str(exc))
        finally:
            end = datetime.now()
            try:
                try:
                    self.task.stop()
                finally:
                    self.task.close()
            except Exception as exc:
                logging.getLogger(__name__).exception("NI task shutdown failed")
                self.error = exc
            if self.count >= LIMIT:
                self.done.wait(DRAIN_SECONDS)
            try:
                elapsed = (end - self.start_time).total_seconds()
                diff = math.floor(abs(self.count / RATE - elapsed)) / max(
                    (self.count + 1) / RATE / 60, elapsed
                )
                fields = {
                    "expID": exp_id,
                    "chNames": list(CHANNELS),
                    "acqRate": RATE,
                    "sample_count": self.count,
                    "startTime": self.start_time.isoformat(),
                    "endTime": end.isoformat(),
                    "acqSecs": elapsed,
                    "missingFraction": diff,
                }
                with self.file as stream:
                    for k, v in fields.items():
                        stream.write(f"{k} = {v!r}\n".encode())
                    stream.write(LOADER.encode())
                Path(self.file.name).rename(self.path)
                self.log(f"Fraction of missing data = {diff:.3%}. Saved {self.path}")
            except Exception as exc:
                logging.getLogger(__name__).exception(
                    "Timeline file finalization failed"
                )
                self.error = exc
                self.log(str(exc))
            self.done.set()

    def stop(self):
        if not self.thread:
            self.log("Timeline is not running")
            return
        self.done.set()
        self.thread.join()
        if self.error:
            raise self.error
        return self.path


def draw_debug(figure, data):
    figure.clear()
    for i, (axis, name) in enumerate(zip(figure.subplots(6, 1), CHANNELS)):
        axis.plot(data[:, i])
        axis.set(ylim=(-10, 10), title=f"{i + 1} - {name}")
    figure.canvas.draw_idle()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exp_id", nargs="?")
    parser.add_argument("--root", type=Path, default=REMOTE)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    recorder = Timeline(args.root)
    if args.debug:
        import matplotlib.pyplot as plt

        fig = plt.figure("Timeline", figsize=(8, 10), layout="constrained")
    recorder.start(args.exp_id, args.debug)
    try:
        previous = None
        while not recorder.done.wait(0.2):
            if args.debug:
                data = recorder.debug_data
                if data is not previous:
                    draw_debug(fig, data)
                previous = data
                plt.pause(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        recorder.stop()


if __name__ == "__main__":
    main()

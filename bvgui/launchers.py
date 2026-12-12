"""Per-machine DAQ scripts. Discovery never runs user code."""

from collections.abc import Callable
from dataclasses import dataclass, field
from inspect import iscoroutinefunction, signature
from pathlib import Path
from runpy import run_path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .experiment import Session

TIMELINE = "daq00_TL"


def discover(folder: Path, settings):
    names = {TIMELINE, *settings}
    for action in ("start", "stop"):
        suffix = f"_{action}.py"
        names.update(
            path.name.removesuffix(suffix)
            for path in (folder / f"daq{action.title()}").glob(
                f"daq[0-9][0-9]_*{suffix}"
            )
        )
    return {name: settings.get(name, "") for name in sorted(names)}


def handler(path: Path, name: str):
    if not path.is_file():
        raise FileNotFoundError(f"Missing DAQ script {path}")
    callback = run_path(str(path)).get(name)
    if not callable(callback) or iscoroutinefunction(callback):
        raise TypeError(f"{path} must define synchronous {name}()")
    try:
        signature(callback).bind(*([None] * (3 if name == "ready" else 1)))
    except TypeError as exc:
        raise TypeError(f"Invalid arguments for {name} in {path}: {exc}") from exc
    return callback


@dataclass
class Device:
    name: str
    session: "Session"
    args: tuple[str, ...]
    start: Callable
    stop: Callable
    state: dict = field(default_factory=dict)

    @property
    def exp_id(self):
        return self.session.exp_id

    @property
    def timeline(self):
        return self.session.timeline

    def log(self, message):
        self.session.log(f"{self.name}: {message}")

    @classmethod
    def load(cls, session, name):
        folder = session.config.folder
        # Resolve both callbacks together. Edits during recording must never
        # change which stop function releases an already-started device.
        return cls(
            name,
            session,
            tuple(session.config.devices[name].split()),
            handler(folder / "daqStart" / f"{name}_start.py", "start"),
            handler(folder / "daqStop" / f"{name}_stop.py", "stop"),
        )

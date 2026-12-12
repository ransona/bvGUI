import json
import logging
import math
import os
import socket
import time
import uuid
from contextlib import contextmanager


def udp(target, data, timeout=None):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(data, target)
        if timeout is not None:
            sock.settimeout(timeout)
            return sock.recv(65535)


def command(server, message):
    raw = udp((server, 64645), message.encode(), 30)
    reply = "".join(chr(c) for c in raw if c >= 32 or c in (9, 10, 13)).strip()
    if reply.upper() not in ("1", "OK"):
        raise RuntimeError(f"Bonvision reply {reply!r}")


def rpc(target, payload, timeout):
    data = udp(
        target,
        json.dumps(payload, separators=(",", ":"), allow_nan=False).encode(),
        timeout,
    )
    try:
        reply = json.loads(data)
    except json.JSONDecodeError:
        clean = "".join(
            c for c in data.decode("utf-8") if ord(c) >= 32 or c in "\t\r\n"
        )
        reply = json.loads(clean[clean.index("{") : clean.rindex("}") + 1])
    if reply.get("status") != "ready":
        raise RuntimeError(str(reply))
    return reply


class Opto:
    def __init__(self, target, exp_id):
        self.target = target
        self.exp_id = exp_id
        self.started = False
        self.prepared = False

    def request(self, action, timeout=600, **fields):
        if not self.target:
            raise ValueError("Configure opto_2p_listener and opto_2p_port")
        reply = rpc(self.target, dict(action=action, **fields), timeout)
        if reply.get("action") != action:
            raise RuntimeError(f"Unexpected reply {reply}")
        if action in ("prep_patterns", "trigger_photo_stim"):
            for key in ("schema_name", "expID", "seq_num"):
                if key in fields and str(reply.get(key)) != str(fields[key]):
                    raise RuntimeError(f"Invalid {key} in {reply}")
        return reply

    def prepare(self, experiment, order, folder=None):
        params = experiment.conditions(order)
        if self.target:
            if folder:
                path = folder / f"{self.exp_id}_update_experiment_params.json"
                path.write_text(
                    json.dumps(dict(expID=self.exp_id, **params)) + "\n",
                    encoding="utf-8",
                )
                params = {"params_path": str(path)}
            self.request("update_experiment_params", 10, expID=self.exp_id, **params)
        optos = [experiment.stims[i - 1].opto() for i in dict.fromkeys(order)]
        if any(optos):
            schemas = {o["schema_name"] for o in optos}
            if len(schemas) != 1:
                raise ValueError("Conflicting opto_2p schemas")
            self.request(
                "prep_patterns",
                expID=self.exp_id,
                schema_name=schemas.pop(),
                seq_nums=list(dict.fromkeys(o["seq_num"] for o in optos)),
            )
            self.prepared = True

    def trigger(self, trial):
        # App Designer defines this helper but Run and Test only call start_trial.
        self.request("trigger_photo_stim", expID=self.exp_id, **trial)
        self.started = True

    def abort(self):
        if self.started:
            self.request("abort_photo_stim")
            self.started = False

    def wait(self):
        deadline = time.monotonic() + 600
        while (remaining := deadline - time.monotonic()) > 0:
            reply = self.request("check_idle", remaining)
            if reply.get("idle"):
                return
            delay = float(reply.get("expected_idle_after_s") or 0)
            time.sleep(delay + 0.05 if math.isfinite(delay) and delay > 0 else 0.25)
        raise TimeoutError("Photostimulation still busy")


@contextmanager
def raster(params, mouse, cancel, log):
    """rasterStimulusRequest.m start, wait and onCleanup stop."""
    if params is None:
        yield lambda: None
        return
    target = (
        os.getenv("BVG_RASTER_HOST") or "158.109.214.227",
        int(os.getenv("BVG_RASTER_PORT") or 8888),
    )
    timeout = float(os.getenv("BVG_RASTER_TRIGGER_TIMEOUT_S") or 30)
    if not 1 <= target[1] <= 65535 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Invalid raster endpoint/timeout")
    if "duration" in params:
        raise ValueError("Raster duration belongs to the schema")
    common = {"1": True, "0": False, "true": True, "false": False}[
        params["common_schema"].strip().lower()
    ]
    if not common and not mouse:
        raise ValueError("Mouse ID required")
    request = {
        "action": "raster_stimulus",
        "request_id": str(uuid.uuid4()),
        "schema_name": params["schema_name"],
        "pattern_name": params["pattern_name"],
        "mouse_id": mouse,
        "common_schema": common,
    }

    def wait():
        deadline = time.monotonic() + duration + timeout + 5
        while time.monotonic() < deadline:
            if cancel():
                return
            status = rpc(target, {"action": "raster_status"}, 5)
            if status["idle"]:
                if not status["raster"]["completed"]:
                    log("Raster stopped before completion")
                return
            time.sleep(0.1)
        raise TimeoutError("Raster did not finish")

    try:
        reply = rpc(target, request, 60)
        duration = reply["duration_s"]
        if (
            reply["request_id"] != request["request_id"]
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise RuntimeError(f"Invalid raster reply {reply}")
        yield wait
    finally:
        try:
            rpc(target, {"action": "raster_stop"}, 3)
        except Exception as exc:
            logging.getLogger(__name__).exception("Raster cleanup failed")
            log(f"Raster stop failed {exc}")

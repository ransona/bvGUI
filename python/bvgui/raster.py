"""Independent opto_raster protocol; opto_2p/SLM messages are unchanged."""

import math
import uuid
from dataclasses import dataclass


def boolean(value, name):
    value = str(value).strip().lower()
    if value not in {"0", "1", "true", "false"}:
        raise ValueError(f"{name} must be 0/1 or true/false")
    return value in {"1", "true"}


@dataclass
class RasterRequest:
    host: str
    port: int
    payload: dict
    trigger_timeout_s: float
    duration_s: float | None = None

    @property
    def wait_timeout_s(self):
        if self.duration_s is None:
            raise ValueError("Resolve the schema pattern duration before playback")
        return (
            self.duration_s
            + (self.trigger_timeout_s if self.payload["external_trigger"] else 0)
            + 5
        )


def build_raster_request(params, config, mouse_id=""):
    if not boolean(params.get("enable", "1"), "enable"):
        return None
    if "duration" in params or "duration_s" in params:
        raise ValueError(
            "Remove duration from opto_raster; it is defined by the schema pattern"
        )
    host = str(params.get("host", "") or config.raster_listener).strip()
    port = int(params.get("port", "") or config.raster_port)
    timeout = float(params.get("trigger_timeout", "30"))
    if not host or not 1 <= port <= 65535:
        raise ValueError("Configure the opto_raster host and UDP port")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("trigger_timeout must be positive finite seconds")
    schema = params.get("schema_name", "").strip()
    pattern = params.get("pattern_name", "").strip()
    if not schema or not pattern:
        raise ValueError("opto_raster requires schema_name and pattern_name")
    common = boolean(params.get("common_schema", "0"), "common_schema")
    if not common and not mouse_id:
        raise ValueError(
            "Mouse-specific raster schemas require the experiment mouse ID"
        )
    # UDP raster requests default to external arm so a missing feature field
    # cannot accidentally turn a microscope stimulus into a software trigger.
    external = boolean(params.get("external_trigger", "1"), "external_trigger")
    payload = dict(
        action="raster_stimulus",
        request_id=str(uuid.uuid4()),
        schema_name=schema,
        pattern_name=pattern,
        mouse_id=mouse_id,
        common_schema=common,
        external_trigger=external,
    )
    source = params.get("external_arm_source", "").strip()
    if external and source:
        payload["external_arm_source"] = source
    return RasterRequest(host, port, payload, timeout)

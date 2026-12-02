import json
import socket
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from bvgui.raster import build_raster_request
from bvgui.legacy_matlab import load_feature_catalog
from bvgui.runtime import ExperimentRunner


def test_separate_raster_feature_catalog():
    root = Path(__file__).resolve().parents[2]
    for machine in ("ar-lab-tl1", "ar-lab-tl2"):
        catalog = {
            item.name: item
            for item in load_feature_catalog(root / "configs" / machine / "features")
        }
        assert "opto_2p" in catalog and "opto_raster" in catalog
        assert "external_trigger" not in catalog["opto_raster"].params
        assert "external_arm_source" not in catalog["opto_raster"].params
        assert "common_schema" in catalog["opto_raster"].params
        assert "duration" not in catalog["opto_raster"].params
        assert catalog["opto_raster"].params == ["schema_name", "pattern_name", "common_schema"]
        assert "external_trigger" not in catalog["opto_2p"].params


def test_raster_request_and_duration():
    config = SimpleNamespace(raster_listener="127.0.0.1", raster_port=8888, raster_trigger_timeout_s=30)
    request = build_raster_request(
        dict(
            schema_name="Raster commissioning test",
            pattern_name="checkerboard_100",
            common_schema="true",
        ),
        config,
    )
    assert "duration_s" not in request.payload
    assert request.payload["common_schema"] is True
    assert "external_trigger" not in request.payload
    assert request.payload["action"] == "raster_stimulus"


def test_raster_client_ready_completion_and_stop_protocol():
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    config = SimpleNamespace(
        raster_listener="127.0.0.1", raster_port=server.getsockname()[1], raster_trigger_timeout_s=30
    )
    messages = []

    def serve():
        for _ in range(2):
            data, address = server.recvfrom(65535)
            message = json.loads(data)
            messages.append(message)
            server.sendto(
                json.dumps(
                    dict(
                        status="ready",
                        request_id=message.get("request_id"),
                        idle=True,
                        duration_s=0.25,
                        raster=dict(completed=True),
                    )
                ).encode(),
                address,
            )

    thread = threading.Thread(target=serve)
    thread.start()
    runner = ExperimentRunner(config, [], lambda _: None)
    request = build_raster_request(
        dict(schema_name="Test", pattern_name="Check", common_schema="true"), config
    )
    runner._start_raster(request)
    runner._wait_for_raster_idle(request)
    thread.join(timeout=2)
    server.close()
    assert [m["action"] for m in messages] == ["raster_stimulus", "raster_status"]


@pytest.mark.parametrize(
    "params", [{"duration": "nan"}, {"duration": "0"}]
)
def test_invalid_requests(params):
    config = SimpleNamespace(raster_listener="127.0.0.1", raster_port=8888, raster_trigger_timeout_s=30)
    with pytest.raises(ValueError):
        build_raster_request(
            dict(schema_name="Test", pattern_name="Check", **params), config
        )


def test_mouse_id_and_common_scope_are_independent():
    config = SimpleNamespace(raster_listener="localhost", raster_port=8888, raster_trigger_timeout_s=30)
    params = dict(schema_name="Example", pattern_name="A", common_schema="false")
    with pytest.raises(ValueError, match="Mouse"):
        build_raster_request(params, config)
    mouse = build_raster_request(params, config, "MOUSE_A")
    assert (
        mouse.payload["mouse_id"] == "MOUSE_A"
        and mouse.payload["common_schema"] is False
    )
    common = build_raster_request(dict(params, common_schema="true"), config, "MOUSE_B")
    assert (
        common.payload["common_schema"] is True
        and common.payload["mouse_id"] == "MOUSE_B"
    )
    assert "duration" not in common.payload and "duration_s" not in common.payload

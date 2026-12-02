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
        catalog = {item.name: item for item in load_feature_catalog(root / "configs" / machine / "features")}
        assert "opto_2p" in catalog and "opto_raster" in catalog
        assert "external_trigger" in catalog["opto_raster"].params
        assert "external_trigger" not in catalog["opto_2p"].params


def test_explicit_raster_request_and_duration():
    config = SimpleNamespace(raster_listener="127.0.0.1", raster_port=8888)
    request = build_raster_request(dict(schema_name="Raster commissioning test", pattern_name="checkerboard_100",
                                         duration="0.25", external_trigger="0"), config)
    assert request.payload["duration_s"] == 0.25
    assert request.payload["external_trigger"] is False
    assert request.payload["action"] == "raster_stimulus"


def test_raster_client_ready_completion_and_stop_protocol():
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    config = SimpleNamespace(raster_listener="127.0.0.1", raster_port=server.getsockname()[1])
    messages = []
    def serve():
        for _ in range(2):
            data, address = server.recvfrom(65535)
            message = json.loads(data)
            messages.append(message)
            server.sendto(json.dumps(dict(status="ready", request_id=message.get("request_id"),
                                         idle=True, raster=dict(completed=True))).encode(), address)
    thread = threading.Thread(target=serve)
    thread.start()
    runner = ExperimentRunner(config, [], lambda _: None)
    request = build_raster_request(dict(schema_name="Test", pattern_name="Check", duration="0.1"), config)
    runner._start_raster(request)
    runner._wait_for_raster_idle(request)
    thread.join(timeout=2)
    server.close()
    assert [m["action"] for m in messages] == ["raster_stimulus", "raster_status"]


@pytest.mark.parametrize("params", [{"duration":"nan"}, {"duration":"0"}, {"external_trigger":"maybe"}])
def test_invalid_requests(params):
    config = SimpleNamespace(raster_listener="127.0.0.1", raster_port=8888)
    with pytest.raises(ValueError):
        build_raster_request(dict(schema_name="Test", pattern_name="Check", **params), config)

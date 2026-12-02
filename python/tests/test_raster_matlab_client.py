"""Opt-in R2019b client test using a loopback mock; never accesses DAQ."""

import json
import os
import socket
import subprocess
import threading
from pathlib import Path

import pytest


@pytest.mark.skipif(
    os.environ.get("BVG_TEST_MATLAB") != "1",
    reason="Set BVG_TEST_MATLAB=1 for offline MATLAB UDP client test",
)
def test_matlab_raster_client_uses_opto_gui_trigger_settings():
    root = Path(__file__).resolve().parents[2]
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    server.settimeout(45)
    messages = []

    def serve():
        try:
            for _ in range(3):
                data, address = server.recvfrom(65535)
                message = json.loads(data)
                messages.append(message)
                server.sendto(
                    json.dumps(
                        dict(
                            status="ready",
                            request_id=message.get("request_id", ""),
                            idle=True,
                            duration_s=0.25,
                            raster=dict(completed=True),
                        )
                    ).encode(),
                    address,
                )
        except OSError:
            pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    code = (
        f"addpath({quote(root)}); load({quote(root / 'configs/ar-lab-tl1/features/opto_raster.mat')}); "
        "params=cell2struct(featureType.vals',featureType.params); params.host='127.0.0.1'; "
        f"setenv('BVG_RASTER_HOST','127.0.0.1'); setenv('BVG_RASTER_PORT','{server.getsockname()[1]}'); "
        "setenv('BVG_RASTER_TRIGGER_TIMEOUT_S','30'); "
        "rasterStimulusRequest(params,'start'); rasterStimulusRequest(params,'wait'); rasterStimulusRequest(params,'stop'); "
        f"issues=checkcode({quote(root / 'bvGUI.m')},'-id'); "
        "assert(~any(strcmp({issues.id},'SYNER'))); disp('MATLAB_RASTER_CLIENT_PASSED');"
    )
    try:
        process = subprocess.run(
            [r"C:\Program Files\MATLAB\R2019b\bin\matlab.exe", "-batch", code],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert process.returncode == 0, process.stdout + process.stderr
        thread.join(timeout=2)
        assert len(messages) == 3
        plays = [m for m in messages if m["action"] == "raster_stimulus"]
        assert len(plays) == 1
        assert "external_trigger" not in plays[0]
        assert "external_arm_source" not in plays[0]
        assert all("duration_s" not in m for m in plays)
        assert all(m["common_schema"] is True for m in plays)
    finally:
        server.close()

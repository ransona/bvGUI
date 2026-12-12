# bvGUI with Timeline-UAB

This branch ports the App Designer application and Timeline to Python. It uses
the layout and callbacks extracted from [bvGUI.mlapp](https://github.com/ransona/bvGUI/blob/c5824666c6d136230005e291a673e799d8a449bd/bvGUI.mlapp).
See [verification and rig checks](PORT.md) for the source revisions, tests and limits.

## Start bvGUI

Use Python 3.11 or newer. From the repository root in an activated environment run

```console
python -m pip install -r requirements.txt
python -m bvgui --machine ar-lab-tl2
```

Omit `--machine` on a configured rig. The machine key comes from COMPUTERNAME
or HOSTNAME. Both `ar-lab-tl1` and `ar-lab-tl2` have settings and stimulus sets.
Install the NI-DAQmx system driver on the acquisition PC. The Python package
alone does not provide that driver.

**Run and Test contact the configured lab equipment.** The GUI starts with
all DAQs selected. Check the machine, server, shared repository and device
addresses before a run. Test uses STIMTEST and does not start the DAQs.
[Raster settings](RASTER_STIMULATION.md) follow the separate raster client.

Load and Save use the original stimulus MAT data format through SciPy.
Import schema creates a stimulus per YAML sequence with zero-based numbering
and writes the generated stimulus set next to the schema. For scripted
generation use `bvgui.protocol.import_schema(path, output=None, name=None)`
or `bvgui.protocol.image_set(folder, zebra=False).save(output_path)`.

## Timeline recordings

See [DAQ launchers and live Timeline access](DAQ.md) for per-machine Python
start/stop files, online samples and optional control of trial advancement.

Enable daq00_TL in bvGUI or start acquisition separately with

```console
python -m bvgui.timeline --debug
```

The standalone command accepts an optional experiment ID and `--root PATH`.
It reserves the next TEST experiment when the ID is omitted. Press Ctrl+C to
stop and finalize. Each recording is one self-contained
`<root>/<animal>/<expID>/<expID>_Timeline.py` file. No MATLAB installation,
HDF5 sidecar or bvGUI checkout is needed to read it. Use NumPy and Python
with a **trusted** recording, since loading a Python module executes code.

```python
import runpy
from pathlib import Path

recording = Path("2026-12-12_01_TEST_Timeline.py")
session = runpy.run_path(str(recording))["timelineSession"]
photodiode = session["daqData"][:, session["chNames"].index("Photodiode")]
seconds = session["time"]
```

The time vector starts at 1 / acqRate. Rows are samples and columns follow
chNames. A recording in progress has a .py.partial suffix. A failed
acquisition can yield a shorter recording. Check feedback and exp_log.txt.
The original experiment outputs remain separate, including the stimulus MAT
file, stimulus order CSV, condition CSV, all-trials CSV, metadata and log.

## Software checks

```console
python -m pip install pytest
python -m pytest -q
```

The suite uses temporary directories, Qt offscreen rendering, simulated
DAQ reads and loopback sockets. No lab endpoint is required.

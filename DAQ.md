# DAQs and live Timeline access

In **Settings → DAQ**, enable **daq00_TL** and press **Run**. Timeline runs
on a background thread in the same process as the GUI and experiment loop.
The GUI polls for a new analysis every 150 ms. Data arrive in 1,000-sample
blocks at 1 kHz. The analysis first appears after five blocks. **Test** uses
the original stimulus-only path and does not start DAQs.

## Adding a remote launcher

For example, create these two files inside `configs/ar-lab-tl2/` to add a
local UDP receiver. Adjust the address, port and payload for your device.

**daqStart/daq04_CAMERA_start.py**

```python
from bvgui import network

def start(device):
    device.state["endpoint"] = ("127.0.0.1", 9000)
    network.udp(device.state["endpoint"], f"GOGO*{device.exp_id}".encode())
    device.log("Start command sent")
```

**daqStop/daq04_CAMERA_stop.py**

```python
from bvgui import network

def stop(device):
    network.udp(device.state["endpoint"], f"STOP*{device.exp_id}".encode())
```

Restart bvGUI after adding or removing pairs. Each name follows
`daqNN_NAME`, with two digits for startup order. Reserve `daq00_TL` for the
built-in recorder. Launchers appear checked by default. Editing an existing
script takes effect on the next Run. Both files for each enabled device are
loaded before the experiment starts, so edits cannot change the matching stop
function mid-run. Use trusted Python files and keep hardware actions inside
the functions, since module-level instructions run when loading the pair.

- `device.exp_id` is the current experiment ID. `device.state` is a private
  dictionary shared by that device's start and stop calls for one experiment.
- `device.args` contains whitespace-separated values from the optional
  matching key under `[daq]` in bvGUI.ini. The existing EyePy and ScanImage
  scripts use those values. ScanImage waits for READY. The example above
  only sends a datagram and does not check receipt.
- `device.timeline` is the same recorder used for online plots.
  `device.session.abort.is_set()` reports cancellation. Use bounded waits.
- Return normally on success. Raise an exception or return False on failure.
  Clean up any partly opened resources inside a failing start function.
  Previously started devices stop in reverse order after failure, abort or
  completion. A failed stop is logged and the remaining devices still stop.

## Reading online data

Inside a launcher, use `frame = device.timeline.latest()`. Within bvGUI use
`self.session.timeline.latest()` during a run. Before the first completed
block or with Timeline disabled, this returns None. Each subsequent frame
contains a read-only rolling view of up to five seconds of all six channels.
The full recording still goes to the experiment's Timeline Python file.

```python
if frame is not None:
    eeg = frame.channel("EPhys1")
    last_second = eeg[-frame.rate:]
    elapsed_seconds = frame.sample_count / frame.rate
```

`frame.analysis` is None during warmup, then contains the plotted trace,
frequencies, amplitudes, delta, theta and theta/delta ratio. As in Timeline-UAB,
the two-second analysis window ends **one block before** the newest samples.
Use the raw channel for a calculation that needs the latest completed block.

## Optional control of trial advancement

Neither machine ships with a gate. To enable one, place a trusted
`trial_gate.py` in the machine folder beside bvGUI.ini. For example, this
checks only that two seconds of data have accumulated.

```python
def ready(frame, trial_index, stimulus_id):
    return frame.sample_count >= 2 * frame.rate
```

The function receives the latest frame before each trial, then each new
frame while waiting. The trial index starts at zero and the stimulus ID at
one. Return False to wait or True to proceed. Keep the function fast and
nonblocking. The check precedes start_trial, resource preload and rig
commands for that trial. It controls advancement, not precise stimulus
onset. The block cadence and preload delay matter for EEG experiments.

A gate requires Timeline to be enabled. Abort exits the wait. An exception,
a stopped recording or a gap over three seconds in received frames causes
the trial loop to stop and devices to shut down. A waiting trial is excluded
from exported trial order. Remove the file to restore unconditional
advancement. No EEG classification rule or threshold is assumed.

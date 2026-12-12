# Port verification

The merge parents are [bvGUI c582466](https://github.com/ransona/bvGUI/commit/c5824666c6d136230005e291a673e799d8a449bd)
and [Timeline-UAB 0cc7ece](https://github.com/ransona/Timeline-UAB/commit/0cc7ece72139ff202f75ad8a161e7ae1c4c4c490).
The implementation follows the embedded document in bvGUI.mlapp. The earlier
Python application, temporary export and autosave files are outside the reference.

## App Designer source

The 3,618-line embedded source and the companion bvGUI.m have identical SHA-256
`148199fba14c891fdb66681d9a2681e9cdc452d2b74ef7bcd8b2a4e2ee8ce1af`.
The original archive remains in the first parent. Run
`python tools/extract_layout.py path/to/bvGUI.mlapp` from the repository root
to regenerate [layout.json](bvgui/layout.json). The manifest contains all 52
child controls, their parents, positions, labels, initial values and 24 event
bindings. Qt converts the bottom-left coordinates and scales by 1.15.
Callback names are the original method names in [gui.py](bvgui/gui.py).

## Verification by workflow

| Reference behavior | Python implementation | Software check |
| --- | --- | --- |
| Machine lookup, INI load/save, settings, feature and DAQ lists | Config, Window.startupFcn | Both machine catalogs, temporary settings, UI initialization |
| Select, add, remove, copy, edit, repeats, variables, New, Load, Save | Window callbacks, Experiment | Offscreen controls, MAT round trips for all 204 supplied sets |
| Build set, tileStim, schema import, two image builders | Experiment.build, import_schema, image_set | Cartesian expansion across multiple selected features, ranges, sequence numbering, image defaults |
| Sequence, ITI, evaluated conditions, one-based stimuli and zero-based trial indices | protocol.py | Per-block randomisation, shuffled linear ITIs, stable condition order and all supplied sets |
| Animal validation, user, description, experiment numbering and metadata | Window.RunButtonPushed, Session.run, new_exp_id | Validation, dialog selection, sequential IDs, metadata assertions |
| mkdir, clear, dataset, preblank, fixed waits, per-trial preload and post-run delay | Session.run and Session.trial | Ordered command and delay trace with fake clock |
| Test selected, STIMTEST, remote dataset, passive trial start | Session.test | Selected condition, inline params and go/no-go exclusion |
| Gratings and movie resources, OSC arrays and TCP framing | rig.py | Encode supplied stimuli, socket pair, reply decoding |
| Go/no-go, valve pulse, single-photon command, VR, interactions, replay, Harp binary data | Session.trial, rig.py, helpers.py | Mocked command order, all seven stored VR sequences, example runs, timestamp and payload |
| Opto enabled checks, schema consistency, condition file, prep, start_trial, check_idle, blank trigger | Stim.opto, Experiment.conditions, Opto | Repeated and selected trials, mixed and duplicate rejection, payload and order assertions |
| Explicit trigger and abort helpers | Opto.trigger and Opto.abort | Exercised separately. Neither Run nor Test calls triggerOpto2pForTrial in the archive |
| Raster validation, start, wait and cleanup | network.raster | Mocked ready/status/stop order and invalid reply cleanup |
| EyePy and ScanImage, startup rollback, reverse shutdown | Session.daq, launchers.py, per-machine Python pairs, udpqml.py and INI endpoints | Both address sets, UDP loopback with READY and confirmation, simulated failure |
| Abort, reset, logs, discard, sync and hashing | Window.execute, Session.finish | Partial export, button states, log opening, marker and hash arguments |
| Stimulus and trial outputs | Experiment.export | MAT order and CSV rows for all bundled sets |
| Timeline config, start, logData, stop, debug | timeline.py | Mock NI task, channel order and ranges, fixed-rate chunks, shortened time limit, error cleanup, integrated run and Python readback |
| Live analysis and six debug plots | analysis.py, timeline.draw_debug | Synthetic 8 Hz peak, original previous-window indexing, spectrum and plot axes |
| Utility generators, OSC test, VR examples and UDP probes | helpers.py | Default MAT structures, mock rig and both loopback probes |

The six manual valve and reward controls have no operational body in the
archive. The GO branch still sends pulseValve. Feature copy assigns to the
next slot, replacing an existing feature there as the source does.

## Launcher and online access checks

The [DAQ extension](DAQ.md) adds custom script discovery and optional trial
control. Tests exercise paired launchers, shared state, missing stops,
mid-run edits, both directions of all bundled remote launchers, and the GUI
plot reading the same live frame while the recording is still open. A
synthetic EPhys1 input holds and releases a trial. Separate checks cover
abort, stale data and disabled Timeline. No EEG classifier is included.

## Scope of verification

The tests use expected behavior read from the archive and Timeline sources.
They do not run MATLAB or compare simultaneous measurements on a rig.
The numeric parser supports arithmetic, lists and colon ranges. The VR reader
translates stored wall, tile, interaction and corridor directives. Arbitrary
MATLAB evaluation and unrelated object serialization from the general-purpose
hlp library are unsupported. UDPqML covers the command structures used by the
DAQ scripts. MAT inputs use SciPy's supported formats. Timeline writes compressed
sample blocks incrementally and stores timestamps as ISO strings. Shutdown
finishes the current read, which can add up to one chunk. Its debug display is
opt-in. Thread scheduling and GUI timing differ from App Designer.

## Remaining rig checks

1. Confirm the shared path and machine-specific DAQ endpoints. Check a short
   TEST recording against known signals on Dev1 ai0, ai4, ai1, ai5, ai2 and ai3.
   Compare channel polarity, sampling rate, time vector and missing-data report.
2. Compare BonVision resource loading, completion messages and frame timing
   with a reference run. Check EyePy and ScanImage READY and STOP replies.
3. Verify external opto and raster listener replies and measured synchronization
   with the lab's commissioning procedures. Check abort and startup rollback.
4. Verify the NAS log, sync, metadata, hash tool and experiment numbering.
   Compare a full-duration run with the three-hour limit. The automated test
   shortens that limit and the drain wait.

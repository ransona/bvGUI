# Separate opto_raster feature

The existing opto_2p/SLM feature and Arduino opto feature are unchanged.
Use the independent **opto_raster** feature in MATLAB or Python bvGUI.

## Feature fields

| Field | Meaning |
| --- | --- |
| enable | 1 enables this request; 0 skips it |
| schema_name | Raster schema name, e.g. Raster commissioning test |
| pattern_name | Pattern within that schema, e.g. checkerboard_100 |
| common_schema | true selects the shared common folder; false selects the experiment mouse |
| external_trigger | 0 = next eligible volume; 1 = wait for a physical TTL then volume |
| external_arm_source | Optional physical terminal override, required if enabled and absent in the schema |
| trigger_timeout | Additional time to wait for an external edge, in seconds |
| host / port | Raster computer endpoint, currently 158.109.214.227:8888 |

**Duration has been removed from the feature.** Each pattern's duration is
saved in the raster schema. Old protocols containing a raster duration field
must be updated; they fail with an explicit instruction instead of silently
changing the stimulation length. Existing opto_2p durations are unaffected.

Mouse ID comes from the experiment's mouse selection, including test runs.
Common-schema selection is independent of that mouse. Endpoints remain
independent of the original opto_2p_listener and opto_2p_port settings.
Python uses raster_listener/raster_port from bvGUI.ini when the feature's host
or port is empty; MATLAB uses the feature's fields.

## Server storage and preparation

In 2P Opto Tools, use the separate **Raster Schema** tab. The SLM Stimulation
Schema controls retain their original location. Raster saves to the same
save_root/schema_root conventions as SLM:

- Mouse schema: `<root>/<mouse ID>/<schema name>/schema.yaml`.
- Common schema: `<root>/common/<schema name>/schema.yaml`.

The configured root is `\\ar-lab-nas1\DataServer\opto_schemas`.
Each schema has multiple named patterns, each with a duration. The timing
offset, AOM delay and associated MATLAB scan configuration belong to the whole
schema. Set Mouse ID or Common schema, capture/bind MATLAB's saved scan config,
review the vertically stacked plane masks, then save the schema.

Running a schema against a different CFG file, edited file or changed live
scan geometry fails before output is prepared. ARM and the manual Trigger
also recheck the scan binding. Absolute motor position is excluded while
relative plane spacing is checked, allowing common schemas across mice.

## Protocol

```json
{"action":"raster_stimulus","request_id":"unique-trial","schema_name":"Raster commissioning test","pattern_name":"alternating_stripes","mouse_id":"ESAB123","common_schema":true,"external_trigger":false}
```

The request contains no duration override. The ready reply carries duration_s
from the saved pattern. Python sends raster_describe first to obtain that
length for its blank visual trial. Both clients use the server's duration for
completion timeout; MATLAB caches the returned duration for the active pattern.
The client never falls back from a missing mouse schema to a common schema.

After resource preload, clients request PREP/ARM and wait for the matching
ready reply before starting the trial. A raster-only trial gets a blank
BonVision grating to produce the normal trial-start edge. With external
triggering enabled, connect the physical edge to the selected verified input.
Without it, playback starts at the next eligible imaging volume after request,
not at a guaranteed BonVision onset.

Clients poll raster_status for successful completion and send raster_stop on
cleanup/abort. A lost stimulation reply is not retried automatically. Missing
schema/pattern, scope mismatch, stale scan config, occupied output or missing
external terminal all produce errors. The test protocol is
`examples/raster_stim_test.json`; catalog files for both machines have the new
common_schema field and no raster duration field.

The backend currently requires 512x512 bidirectional scanning with one or at
least four frames per volume. Pattern duration includes the ending low guard
and is quantized to a resonant sample tick. Actual optical output, physical
input wiring and spatial alignment require microscope measurements.

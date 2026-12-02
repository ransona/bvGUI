# Separate raster stimulation feature

Add **opto_raster** to a stimulus in either MATLAB or Python bvGUI. This is a
new feature; the existing **opto_2p** definitions, handlers and wire protocol,
and the original **opto**/Arduino feature are unchanged.

The Python example protocol is `examples/raster_stim_test.json`. Both machine
feature catalogs include `opto_raster.mat`, so MATLAB's normal Add Feature UI
also discovers it. Python reads the same catalogs.

Feature settings:

| Field | Meaning |
| --- | --- |
| enable | 1 enables this request; 0 skips it |
| schema_name | Published raster schema name, e.g. `Raster commissioning test` |
| pattern_name | Pattern key, e.g. `checkerboard_100` or `alternating_stripes` |
| duration | Requested finite record length in seconds |
| external_trigger | 0 = next eligible volume after request; 1 = wait for physical TTL, then volume |
| external_arm_source | Optional physical terminal override; required with triggering on if the schema has none |
| trigger_timeout | Maximum additional wait for an external edge, in seconds |
| host / port | Raster computer endpoint; defaults `158.109.214.227:8888` |

The raster endpoint is independent of `opto_2p_listener` and `opto_2p_port`.
Python can use `raster_listener` / `raster_port` from bvGUI.ini if the feature's
endpoint fields are empty. MATLAB uses the feature's host and port directly.

In 2P Opto Tools, choose **Stimulation Schema → Raster schema**, open the test
schema, capture the microscope's scan settings, and **Save and select for UDP**.
This publishes all named patterns under the selected machine/path's
`raster_schemas/<schema name>.yaml`. The supplied raster machine configuration
already includes the commissioning test schema. Start imaging with its volume
counter reset while idle before each Grab. Existing MATLAB controller objects
must be replaced by restarting MATLAB after updating the backend code.

The request sent after resource preload is:

```json
{"action":"raster_stimulus","request_id":"unique-trial-id","schema_name":"Raster commissioning test","pattern_name":"checkerboard_100","duration_s":1.0,"external_trigger":false}
```

Both clients wait for the matching `ready` reply before starting the physical
trial. Raster-only trials get a blank BonVision grating to produce the normal
trial-start edge. With external triggering on, wire that edge to the selected
verified DAQ input. With it off, playback starts at the next eligible imaging
volume after the request; it is not locked to BonVision onset.

Clients poll `raster_status` after the visual trial and require completed output
before advancing. They send `raster_stop` on cleanup/abort. A lost reply is not
retried automatically, because the command may already have executed. Unknown
schemas/patterns, missing trigger terminals, and occupied output return errors.

Duration includes the final low guard and is quantized to the microscope's
resonant tick. Thus a sub-guard request may contain no HIGH ticks. The backend
currently requires 512×512 bidirectional scanning and supported plane counts.

Validation covers the Python feature catalog/client, both trigger modes in
the R2019b MATLAB UDP client against a loopback mock, and a complete simulated
bvGUI trial against the actual 2P Opto Tools Qt server. Physical TTL arrival,
network routing between experiment computers and optical alignment need local
microscope verification.

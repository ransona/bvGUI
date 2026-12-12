import csv

import numpy as np
import pytest

from bvgui.experiment import ROOT, Config
from bvgui.helpers import generate_defaults
from bvgui.protocol import (
    Experiment,
    Feature,
    Stim,
    catalog,
    image_set,
    import_schema,
    iti_sequence,
    read_mat,
    vector,
)
from bvgui.rig import Rig, vr_commands

FILES = sorted((ROOT / "configs").glob("*/stimsets/**/*.mat"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_stimsets(path, tmp_path):
    e = Experiment.load(path)
    e.save(tmp_path / "roundtrip.mat")
    assert Experiment.load(tmp_path / "roundtrip.mat") == e
    r = e.resolve()
    seq = r.sequence(False)
    assert len(seq) == sum(s.reps for s in r.stims) * int(r.seqreps)
    conditions = r.conditions(seq)
    assert [
        conditions["stimulus_conditions"][i]["stimulus_id"]
        for i in conditions["trial_condition_indices"]
    ] == seq
    rig = Rig.__new__(Rig)
    from unittest.mock import Mock

    rig.socket = Mock()
    for s in r.stims:
        for f in s.features:
            if f.name == "vr":
                for method, args, kwargs in vr_commands(f.params["vr_command"]):
                    getattr(rig, method)(*args, **kwargs)
            if f.name == "grating":
                rig.gratings(**f.params)
            if f.name == "movie":
                rig.video(**f.params)
    r.export(tmp_path, "run", seq, iti_sequence(e.iti, len(seq)))
    assert (
        np.atleast_1d(read_mat(tmp_path / "run_stim.mat", "expDat").stimOrder).tolist()
        == seq
    )
    with (tmp_path / "run_all_trials.csv").open() as file:
        assert [int(row["stim"]) for row in csv.DictReader(file)] == seq


def test_catalogs_and_builders(tmp_path):
    for m in ("ar-lab-tl1", "ar-lab-tl2"):
        cfg = Config(m)
        assert {f.name for f in catalog(cfg.folder / "features")} == {
            "go_nogo",
            "grating",
            "movie",
            "opto",
            "opto_2p",
            "opto_raster",
            "vr",
        }
        cfg.path = tmp_path / "settings.ini"
        cfg.server = "localhost"
        cfg.save()
        assert "bv_server = localhost" in cfg.path.read_text()
    generate_defaults(tmp_path)
    assert catalog(tmp_path / "features")[0].params == {"vr_command": "", "vr_name": ""}
    assert read_mat(tmp_path / "stimuli/stimulus.mat", "stimType").params == "Repeats"
    assert image_set(tmp_path).resolve().stims[0].features[0].params["height"] == "60"
    assert (
        image_set(tmp_path, True).resolve().stims[0].features[0].params["height"]
        == "50.6"
    )


def test_build_and_export(tmp_path):
    s = Stim(
        [
            Feature("grating", {"x": "x", "onset": "1", "duration": "2"})
            for _ in range(2)
        ],
        2,
    )
    e = Experiment([s], "x=3^2;", "[1 4]", "2")
    assert e.resolve().stims[0].features[0].params["x"] == "9"
    e.build(1, [1, 2], {"x": vector("1:2:5"), "duration": vector("[2,4]")}, True)
    assert [s.features[1].params["x"] for s in e.stims] == list("113355")
    seq = e.sequence(True)
    assert sorted(seq[:12]) == sorted(seq[12:]) == sorted(list(range(1, 7)) * 2)
    assert sorted(iti_sequence(e.iti, 4)) == [1, 2, 3, 4]
    e.export(tmp_path, "x", [2, 1], [0, 0])
    assert (tmp_path / "x_stim_order.csv").read_text() == "2\n1\n"
    assert (
        (tmp_path / "x_stim.csv")
        .read_text()
        .splitlines()[1]
        .startswith("3,2,1,grating,1,")
    )


def test_schema(tmp_path):
    path = tmp_path / "schema.yaml"
    path.write_text("sequences:\n  z: {}\n  a: {}\n")
    e = import_schema(path)
    assert Experiment.load(tmp_path / f"{tmp_path.name}_bvgui.mat") == e
    assert [s.opto()["seq_num"] for s in e.stims] == [0, 1]
    assert e.conditions([2, 1, 2])["trial_condition_indices"] == [0, 1, 0]
    e.stims.append(Stim())
    with pytest.raises(ValueError):
        e.conditions([2, 3])
    e.stims[0].features *= 2
    with pytest.raises(ValueError):
        e.conditions([1])

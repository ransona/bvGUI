"""bvGUI.m experiment structures, builders and saveForPython exports."""

import ast
import csv
import itertools
import math
import operator
import random
import re
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml
from scipy.io import loadmat, savemat


def text(x):
    return "" if isinstance(x, np.ndarray) and not x.size else str(x)


def items(x):
    return list(x.flat) if isinstance(x, np.ndarray) else [x]


@dataclass
class Feature:
    name: str
    params: dict[str, str]

    @classmethod
    def read(cls, raw, name=None):
        keys = items(raw.params)
        vals = items(raw.vals)
        return cls(
            name or text(raw.name),
            dict(zip(map(text, keys), map(text, vals), strict=True)),
        )

    def enabled(self):
        return self.params.get("enable", "1").strip() == "1"


@dataclass
class Stim:
    features: list[Feature] = field(default_factory=list)
    reps: int = 1

    def opto(self):
        selected = [
            f.params for f in self.features if f.name == "opto_2p" and f.enabled()
        ]
        if not selected:
            return None
        if len(selected) > 1:
            raise ValueError("Only one enabled opto_2p feature per stimulus")
        schema = selected[0]["schema_name"].strip()
        n = float(selected[0]["seq_num"])
        if not schema or not n.is_integer():
            raise ValueError("Invalid schema_name or seq_num")
        return {"schema_name": schema, "seq_num": int(n)}


def read_mat(path, key):
    return loadmat(path, squeeze_me=True, struct_as_record=False)[key]


def catalog(folder):
    return [
        Feature.read(read_mat(p, "featureType"), p.stem)
        for p in sorted(folder.glob("*.mat"))
    ]


def number(expr):
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
    }

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in ("pi", "NaN", "Inf"):
            return getattr(math, node.id.lower())
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * visit(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError(f"Invalid number {expr}")

    return visit(ast.parse(str(expr).strip().replace("^", "**"), mode="eval").body)


def vector(expr):
    raw = str(expr).strip().strip("[]")
    try:
        return [number(raw)]
    except (SyntaxError, ValueError):
        pass
    values = []
    for part in re.split(r"[,;\s]+", re.sub(r"\s*:\s*", ":", raw.strip())):
        nums = list(map(number, part.split(":")))
        if len(nums) == 1:
            values.extend(nums)
        else:
            start, step, end = nums if len(nums) == 3 else (nums[0], 1, nums[1])
            count = math.floor((end - start) / step + 1e-10) + 1
            values.extend(start + step * i for i in range(count))
    return values


def numeric(value):
    try:
        vs = vector(value)
        return vs[0] if len(vs) == 1 else vs
    except (SyntaxError, ValueError, ArithmeticError):
        return value.strip()


def iti_sequence(expr, n):
    values = vector(expr)
    if len(values) == 1:
        return values * n
    result = (
        np.linspace(min(values), max(values), n).tolist() if n != 1 else [max(values)]
    )
    random.shuffle(result)
    return result


@dataclass
class Experiment:
    stims: list[Stim] = field(default_factory=list)
    vars: str = ""
    iti: str = "1"
    seqreps: str = "10"
    pauseafterpreload: str = "5"

    @classmethod
    def load(cls, path):
        raw = read_mat(path, "expData")
        stims = [
            Stim([Feature.read(f) for f in items(s.features)], int(float(s.reps)))
            for s in items(raw.stims)
        ]
        return cls(
            stims,
            **{
                k: text(getattr(raw, k, getattr(cls, k)))
                for k in ("vars", "iti", "seqreps", "pauseafterpreload")
            },
        )

    def mat_stims(self):
        out = np.empty(len(self.stims), dtype=[("features", "O"), ("reps", "O")])
        for i, s in enumerate(self.stims):
            fs = np.empty(
                len(s.features), dtype=[("vals", "O"), ("params", "O"), ("name", "O")]
            )
            for j, f in enumerate(s.features):
                fs[j] = tuple(
                    np.array(list(v), dtype=object)
                    for v in (f.params.values(), f.params, [f.name])
                )
            out[i] = fs, float(s.reps)
        return out

    def save(self, path):
        savemat(path, {"expData": dict(vars(self), stims=self.mat_stims())})

    def sequence(self, randomise):
        order = []
        for _ in range(int(number(self.seqreps))):
            block = [i for i, s in enumerate(self.stims, 1) for _ in range(s.reps)]
            if randomise:
                random.shuffle(block)
            order.extend(block)
        return order

    def resolve(self, test=False):
        result = deepcopy(self)
        variables = {}
        for assignment in self.vars.split(";"):
            if not assignment.strip():
                continue
            if not test:
                assignment = assignment.replace(" ", "")
            key, val = map(str.strip, assignment.split("=", 1))
            if val.startswith(("'", '"')):
                value = ast.literal_eval(val)
            else:
                value = "  ".join(f"{v:.5g}" for v in vector(val))
            variables[key] = value
        for stim in result.stims:
            for f in stim.features:
                f.params = {k: variables.get(v, v) for k, v in f.params.items()}
        return result

    def build(self, base, indices, axes, replace):
        if not 1 <= base <= len(self.stims):
            raise ValueError("Invalid base stimulus")
        template = self.stims[base - 1]
        generated = []
        for row in itertools.product(*axes.values()):
            stim = deepcopy(template)
            for i in indices:
                if not 1 <= i <= len(stim.features):
                    raise ValueError("Invalid feature")
                params = stim.features[i - 1].params
                for key, val in zip(axes, row):
                    if key not in params:
                        raise ValueError(f"Unknown parameter {key}")
                    params[key] = f"{val:.5g}"
            generated.append(stim)
        if replace:
            del self.stims[base - 1]
        self.stims.extend(generated)

    def conditions(self, order):
        ids = list(dict.fromkeys(order))
        optos = [self.stims[i - 1].opto() for i in ids]
        if any(optos) and not all(optos):
            raise ValueError(
                "Every selected condition must contain one enabled opto_2p"
            )
        conditions = []
        for i, opto in zip(ids, optos):
            s = self.stims[i - 1]
            features = (
                [{"name": "opto_2p", "params": opto}]
                if opto
                else [
                    {
                        "name": f.name,
                        "params": {k: numeric(v) for k, v in f.params.items()},
                    }
                    for f in s.features
                    if f.name not in ("opto", "opto_2p") or f.enabled()
                ]
            )
            conditions.append({"stimulus_id": i, "reps": s.reps, "features": features})
        return {
            "stimulus_conditions": conditions,
            "trial_condition_indices": [ids.index(i) for i in order],
        }

    def export(self, folder, exp_id, order, itis):
        savemat(
            folder / f"{exp_id}_stim.mat",
            {
                "expDat": {
                    "expID": exp_id,
                    "stimOrder": np.array(order, float),
                    "itiSeq": itis,
                    "stims": self.mat_stims(),
                }
            },
        )
        columns = sorted(
            {
                (j, k)
                for s in self.stims
                for j, f in enumerate(s.features)
                for k in (*f.params, "type")
            }
        )
        header = ["duration"] + [f"F{j + 1}_{k}" for j, k in columns]
        rows = []
        for s in self.stims:
            duration = 0
            values = {}
            for j, f in enumerate(s.features):
                if {"onset", "duration"} <= f.params.keys():
                    duration = max(
                        duration,
                        number(f.params["onset"]) + number(f.params["duration"]),
                    )
                values.update(
                    {(j, k): v for k, v in dict(f.params, type=f.name).items()}
                )
            rows.append([f"{duration:g}"] + [values.get(c, "NaN") for c in columns])
        for suffix, table in [
            ("stim_order", [[i] for i in order]),
            ("stim", [header, *rows]),
            ("all_trials", [["stim", *header], *[[i, *rows[i - 1]] for i in order]]),
        ]:
            with (folder / f"{exp_id}_{suffix}.csv").open(
                "w", newline="", encoding="utf-8"
            ) as file:
                csv.writer(file).writerows(table)


def import_schema(path, output=None, name=None):
    path = Path(path).resolve()
    name = name or path.parent.name
    sequences = yaml.safe_load(path.read_text(encoding="utf-8"))["sequences"]
    if not isinstance(sequences, dict) or not sequences:
        raise ValueError("No sequences in schema")
    exp = Experiment(
        [
            Stim([Feature("opto_2p", {"schema_name": name, "seq_num": str(i)})])
            for i in range(len(sequences))
        ],
        seqreps="1",
    )
    exp.save(output or path.with_name(name + "_bvgui.mat"))
    return exp


def image_set(folder, zebra=False):
    params = {
        "width": 90,
        "height": 50.6 if zebra else 60,
        "x": -90,
        "y": 0,
        "loop": 0,
        "speed": 30,
        "onset": 0,
        "duration": 30,
    }
    variables = " ".join(f"{k}={v};" for k, v in params.items())
    return Experiment(
        [
            Stim(
                [
                    Feature(
                        "movie", dict(name=str(p), angle="0", **{k: k for k in params})
                    )
                ]
            )
            for p in sorted(Path(folder).iterdir())
            if p.is_dir()
        ],
        variables,
        "0",
        "1",
    )

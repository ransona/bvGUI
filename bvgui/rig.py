"""OSC over TCP, Rig and Wall from the App Designer support library."""

import ast
import re
import select
import socket
import struct
from enum import IntEnum

import numpy as np

from .protocol import number


class Wall(IntEnum):
    Left = 0
    Right = 1
    Top = 2
    Bottom = 3
    Front = 4


def osc_string(s):
    data = s.encode("utf8")
    return data + bytes(4 - len(data) % 4)


def encode(path, tags, *args):
    data = osc_string(path) + osc_string("," + tags)
    for tag, arg in zip(tags.replace("[", "").replace("]", ""), args, strict=True):
        if tag == "s":
            data += osc_string(arg)
        elif tag == "f":
            data += struct.pack(">f", number(arg))
        elif tag == "i":
            data += struct.pack(">I", int(arg))
        else:
            raise ValueError(tag)
    return data


def decode(data):
    pos = 0

    def string():
        nonlocal pos
        end = data.index(0, pos)
        s = data[pos:end].decode()
        pos = (end + 4) // 4 * 4
        return s

    fields = [string()]
    for tag in string().lstrip(","):
        if tag in "[]":
            continue
        if tag == "s":
            fields.append(string())
        else:
            fields.append(struct.unpack_from({"i": ">I", "f": ">f"}[tag], data, pos)[0])
            pos += 4
    return fields


class Rig:
    def __init__(self, host):
        self.socket = socket.create_connection((host, 4002), timeout=1000)

    def close(self):
        self.socket.close()

    def send(self, path, tags="i", *args):
        data = encode("/" + path, tags, *(args or (0,)))
        self.socket.sendall(struct.pack(">I", len(data)) + data)

    def receive(self, cancel):
        def read(n):
            buf = bytearray()
            while len(buf) < n:
                if cancel():
                    return None
                if not select.select([self.socket], [], [], 0.05)[0]:
                    continue
                piece = self.socket.recv(n - len(buf))
                if not piece:
                    raise ConnectionError("Bonvision disconnected")
                buf.extend(piece)
            return bytes(buf)

        header = read(4)
        if header:
            data = read(struct.unpack(">I", header)[0])
            if data:
                return decode(data)

    def reset(self):
        self.send("clear")
        self.send("experiment", "s", "")

    def gratings(self, **params):
        values = {
            "angle": 0,
            "width": 20,
            "height": 20,
            "x": 0,
            "y": 0,
            "contrast": 1,
            "opacity": 1,
            "phase": 0,
            "freq": 0.1,
            "speed": 0,
            "dcycle": "NaN",
            "onset": 0,
            "duration": 1,
        }
        self.send(
            "gratings",
            "[fffff][ffffff][ff]",
            *(params.get(k, v) for k, v in values.items()),
        )

    def video(self, name, **params):
        values = {
            "angle": 0,
            "width": 20,
            "height": 20,
            "x": 0,
            "y": 0,
            "loop": 1,
            "speed": 30,
            "name": name.split("\\")[-1],
            "onset": 0,
            "duration": 2,
        }
        self.send(
            "video", "[fffff][ffs][ff]", *(params.get(k, v) for k, v in values.items())
        )

    def tile(self, wall, position=0, extent=1, texture="Transparent"):
        self.send("tile", "iffs", wall, position, extent, texture)

    def corridor(self, length, width=1, height=1, x=0, y=0, position=0):
        self.send("corridor", "ffffff", length, width, height, x, y, position)

    def interaction(self, name, tags, args):
        self.send("interaction/" + name, tags, *args)

    def replay(self, exp_id, trial):
        self.send("replay", "si", exp_id, trial)

    def background(self, color):
        self.send("background", "s", color)

    def failure(self):
        self.send("failure")


def vr_commands(source):
    """Translate the stored tile/corridor mini-language without executing scripts."""
    records = {}
    for statement in source.split(";"):
        s = statement.strip()
        if not s:
            continue
        if m := re.fullmatch(r"(\w+)\.(\w+)\s*=\s*(.+)", s):
            value = m[3]
            if value.startswith("Wall."):
                value = Wall[value[5:]]
            elif value.startswith(("'", '"')):
                value = ast.literal_eval(value)
            else:
                value = number(value)
            records.setdefault(m[1], {})[m[2]] = value
        elif m := re.fullmatch(r"rig\.(tile|corridor)\((\w+)\)", s):
            yield m[1], (), records[m[2]].copy()
        elif m := re.fullmatch(r"rig\.interaction\((.*)\)", s):
            name, tags, args = ast.literal_eval(
                "(" + m[1].replace("{", "[").replace("}", "]") + ")"
            )
            yield "interaction", (name, tags, args), {}
        else:
            raise ValueError(f"Unknown VR directive {s}")


def harpread(path):
    raw = np.fromfile(path, dtype=np.uint8)
    stride = int(raw[1]) + 2
    messages = raw.reshape(-1, stride)
    dtype = {
        1: "u1",
        2: "<u2",
        4: "<u4",
        8: "<u8",
        129: "i1",
        130: "<i2",
        132: "<i4",
        136: "<i8",
        68: "<f4",
    }[int(raw[4]) & ~16]
    seconds = (
        messages[:, 5:9].copy().view("<u4")
        + messages[:, 9:11].copy().view("<u2") * 32e-6
    )
    return np.column_stack((seconds, messages[:, 11:-1].copy().view(dtype)))

"""Commissioning tools and example sequences from the bvGUI support folders."""

import socket
from datetime import datetime

import numpy as np
from scipy.io import savemat

from .rig import Wall


def generate_defaults(folder):
    for subdir, name, key, params, vals in [
        ("features", "vr", "featureType", ["vr_command", "vr_name"], ["", ""]),
        ("stimuli", "stimulus", "stimType", ["Repeats"], ["1"]),
    ]:
        path = folder / subdir
        path.mkdir(parents=True, exist_ok=True)
        savemat(
            path / f"{name}.mat",
            {key: {"params": np.array(params, object), "vals": np.array(vals, object)}},
        )


def legacy_loopback(receiver_port=40133, sender_port=40134, timeout=2):
    return loopback(receiver_port, sender_port, timeout, legacy=True)


def loopback(receiver_port=40123, sender_port=0, timeout=2, legacy=False):
    prefix = b"bvgui_udp_legacy_" if legacy else b"bvgui_udp_"
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender,
    ):
        for sock, port in [(receiver, receiver_port), (sender, sender_port)]:
            sock.bind(("127.0.0.1", port))
            sock.settimeout(timeout)
        sender.sendto(prefix + b"probe", receiver.getsockname())
        probe, address = receiver.recvfrom(65535)
        receiver.sendto(prefix + b"reply", address)
        reply = sender.recv(65535)
        return {
            "one_way_ok": probe == prefix + b"probe",
            "reply_ok": reply == prefix + b"reply",
            "received_message": probe.decode(),
            "reply_message": reply.decode(),
            "sender_port": sender.getsockname()[1],
            "receiver_port": receiver.getsockname()[1],
        }


def vr_example(rig):
    rig.tile(Wall.Bottom, 3, 6, "cat1")
    for pos, pair in enumerate(["WB", "BW", "WB", "WB", "BB", "WB"]):
        for wall, color in enumerate(pair):
            rig.tile(wall, pos, 1, "White" if color == "W" else "Black")
    rig.tile(Wall.Left, 6, 1, "cat1")
    rig.interaction("endEntry", "f", [2000])
    rig.tile(Wall.Right, 6, 1, "cat1")
    rig.corridor(6, 1.2, 3, position=1)


def test2(rig):
    for pos, pattern in enumerate(
        [
            ("vert", "hor"),
            ("dots", "dots"),
            ("hor", "vert"),
            ("check", "check"),
            ("Black", "Black"),
        ]
    ):
        if pos == 4:
            rig.interaction("endEntry", "f", [10])
        for wall in [1, 0, 2, 3] if pos == 4 else range(4):
            rig.tile(wall, pos * 2, 2, pattern[wall // 2])
    rig.corridor(9, 1.2)


def osc_test(rig):
    exp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_S1")
    rig.send("resource", "s", "Videos/Blink")
    rig.send("preload")
    rig.send("experiment", "s", exp)
    rig.gratings(width=30, height=30, x=-15, y=-5, duration=2)
    rig.gratings(width=15, height=15, x=15, y=-5, angle=45, duration=2, speed=1)
    rig.video(name="Blink", y=20, speed=2, onset=1, duration=2)
    rig.send("start")
    rig.receive(lambda: False)
    rig.send("clear")
    rig.send("experiment", "s", exp)
    rig.send("pulseValve")
    rig.send("success")
    rig.gratings(width=120, height=120, angle=30, duration=2)
    rig.send("go", "fffi", 1000, 500, 1000, 2)
    rig.receive(lambda: False)
    rig.send("experiment", "s", exp)
    rig.gratings(width=120, height=120, duration=2)
    rig.send("nogo", "fffi", 500, 500, 1000, 1)
    rig.receive(lambda: False)
    rig.send("experiment", "s", exp)
    rig.interaction("rewardLick", "ii", [2, 1])
    rig.interaction("endLick", "if", [3, 3000])
    rig.tile(0, 0, 1, "White")
    rig.tile(1, 0, 1, "Black")
    for name, tags, args, wall, pos, color in [
        ("teleportLick", "fii", [0, 3, 3], 0, 1, "Black"),
        ("rewardEntry", "fi", [1000, 2], 1, 1, "White"),
        ("endEntry", "f", [2000], 0, 2, "White"),
        ("teleportEntry", "fi", [0, 2], 1, 2, "Black"),
        ("gainEntry", "fi", [0.1, 1], 2, 1, "Black"),
    ]:
        rig.interaction(name, tags, args)
        rig.tile(wall, pos, 1, color)
    rig.corridor(3, 1.2)
    rig.receive(lambda: False)
    rig.send("experiment", "s", exp)
    rig.replay(exp, 3)
    rig.receive(lambda: False)

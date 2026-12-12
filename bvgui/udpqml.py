"""UDPqML scalar command structures used by the ScanImage listeners."""

import secrets
import socket
import struct
import time
from io import BytesIO


def packet(command, metadata=(), confirm_id=None, confirm=False):
    def string(value):
        data = value.encode("latin1")
        return struct.pack("<BI", 0, len(data)) + data

    def cell(items):
        return struct.pack("<BBII", 33, 2, len(items), 1) + b"".join(items)

    fields = {
        "messageData": string(command)
        if command
        else struct.pack("<BBII", 17, 2, 0, 0),
        "messageType": string("COM" if command else "OK"),
    }
    if metadata:
        # hlp_serialize packs a row of strings as one string, lengths and empty flags.
        n = len(metadata)
        fields["meta"] = (
            bytes([36])
            + string("".join(metadata))
            + struct.pack("<BBII", 24, 2, 1, n)
            + b"".join(struct.pack("<I", len(item)) for item in metadata)
            + struct.pack("<BBII", 133, 2, n, 1)
            + bytes(not item for item in metadata)
        )
    fields["confirm"] = struct.pack("<Bd", 1, confirm)
    fields["confirmID"] = struct.pack(
        "<Bd", 1, secrets.randbelow(1000001) if confirm_id is None else confirm_id
    )
    return (
        struct.pack("<BI", 128, len(fields))
        + b"".join(struct.pack("<I", len(key)) for key in fields)
        + "".join(fields).encode()
        + struct.pack("<IIIB", 2, 1, 1, 1)
        + cell(fields.values())
    )


def unpack_packet(data):
    stream = BytesIO(data)

    def read(fmt):
        return struct.unpack("<" + fmt, stream.read(struct.calcsize("<" + fmt)))[0]

    def value():
        tag = read("B")
        if tag == 0:
            return stream.read(read("I")).decode("latin1")
        if tag == 1:
            return read("d")
        if tag == 200:
            return ""
        if tag == 36:
            text = value()
            lengths = value()
            value()  # flags distinguishing empty character arrays
            start = 0
            items = []
            for length in lengths:
                items.append(text[start : start + length])
                start += length
            return items
        if tag in (33, 17, 24, 133):
            count = 1
            for _ in range(read("B")):
                count *= read("I")
            if count > len(data):
                raise ValueError("Invalid dimensions")
            if tag == 33:
                return [value() for _ in range(count)]
            if tag == 24:
                return [read("I") for _ in range(count)]
            if tag == 133:
                return [read("B") for _ in range(count)] if count != 1 else read("B")
            if count == 0:
                return None
            if count == 1:
                return read("d" if tag == 17 else "B")
        raise ValueError(f"Unsupported UDPqML field tag {tag}")

    if read("B") != 128 or (n := read("I")) > 32:
        raise ValueError("Expected UDPqML message")
    lengths = [read("I") for _ in range(n)]
    keys = [stream.read(size).decode("ascii") for size in lengths]
    if stream.read(13) != struct.pack("<IIIB", 2, 1, 1, 1):
        raise ValueError("Expected scalar structure")
    return dict(zip(keys, value(), strict=True))


def request(host, port, local_port, command, exp_id, timeout=30):
    target = (socket.gethostbyname(host), port)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("", local_port))
        sock.sendto(packet(command, [exp_id]), target)
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            data, source = sock.recvfrom(65535)
            if source[0] != target[0]:
                continue
            reply = unpack_packet(data)
            if reply.get("confirm"):
                sock.sendto(packet("", confirm_id=reply["confirmID"]), target)
            if (
                reply.get("messageType") == "COM"
                and reply.get("messageData") == "READY"
            ):
                return
        raise TimeoutError("ScanImage READY timed out")

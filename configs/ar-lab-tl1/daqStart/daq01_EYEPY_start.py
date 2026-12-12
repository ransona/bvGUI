from bvgui import network


def start(device):
    _, host, port = device.args
    network.udp((host, int(port)), f"GOGO*{device.exp_id}".encode())

from bvgui import network


def stop(device):
    _, host, port = device.args
    network.udp((host, int(port)), f"STOP*{device.exp_id}".encode())

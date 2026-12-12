from bvgui import udpqml


def start(device):
    _, host, remote, local, _ = device.args
    udpqml.request(host, int(remote), int(local), "GOGO", device.exp_id, 30)

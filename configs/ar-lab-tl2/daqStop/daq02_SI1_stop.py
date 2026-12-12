from bvgui import udpqml


def stop(device):
    _, host, remote, local, timeout = device.args
    udpqml.request(host, int(remote), int(local), "STOP", device.exp_id, int(timeout))

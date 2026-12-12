import argparse

from .gui import Q, Window

parser = argparse.ArgumentParser()
parser.add_argument("--machine")
args = parser.parse_args()
app = Q.QApplication([])
window = Window(args.machine)
window.show()
window.plot.move(window.x() + window.width() + 30, window.y())
window.plot.show()
raise SystemExit(app.exec())

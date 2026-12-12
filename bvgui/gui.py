"""Qt rendering of the controls and callbacks in bvGUI.mlapp."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from queue import SimpleQueue

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6 import QtCore, QtGui
from PySide6 import QtWidgets as Q

from .analysis import draw_analysis
from .experiment import Config, Session, validate_animal
from .protocol import Experiment, Stim, catalog, import_schema, vector

LAYOUT = json.loads(Path(__file__).with_name("layout.json").read_text())
WIDGETS = {
    "label": Q.QLabel,
    "listbox": Q.QListWidget,
    "table": Q.QTableWidget,
    "button": Q.QPushButton,
    "panel": Q.QGroupBox,
    "editfield": Q.QLineEdit,
    "checkbox": Q.QCheckBox,
    "textarea": Q.QPlainTextEdit,
}
USERS = ["adamranson", "albertestop", "joaoribeiros", "rubencorreia", "yannickbollmann"]


class Window(Q.QWidget):
    def __init__(self, machine=None):
        super().__init__()
        self.config = Config(machine)
        self.setWindowTitle("bvGUI")
        self.setStyleSheet("QWidget {font-size: 13px} QPushButton {padding: 0px}")
        self.setFixedSize(*[round(n * 1.15) for n in LAYOUT["size"]])
        self.busy = False
        self.messages = SimpleQueue()
        self.session = None
        self.last_user = ""
        self.last_log = None
        self.filename = ""
        self.exp = Experiment(iti="2")
        self.createComponents()
        self.startupFcn()

    def createComponents(self):
        for name, spec in LAYOUT["controls"].items():
            parent = (
                self if spec["parent"] == "UIFigure" else getattr(self, spec["parent"])
            )
            widget = WIDGETS[spec["kind"]](parent)
            setattr(self, name, widget)
            widget.setObjectName(name)
            x, y, w, h = spec["position"]
            widget.setGeometry(
                round(x * 1.15),
                parent.height() - round((y + h) * 1.15),
                round(w * 1.15),
                round(h * 1.15),
            )
            if "Text" in spec:
                widget.setText(spec["Text"])
            if "Title" in spec:
                widget.setTitle(spec["Title"])
            if isinstance(widget, Q.QLabel):
                widget.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                widget.setWordWrap(True)
            if isinstance(widget, Q.QCheckBox):
                widget.setChecked(spec["Value"])
            if isinstance(widget, Q.QLineEdit):
                widget.setText(spec.get("Value", ""))
            for event, method in spec.get("callbacks", {}).items():
                signal = {
                    "ButtonPushedFcn": "clicked",
                    "ValueChangingFcn": "textEdited",
                    "CellEditCallback": "cellChanged",
                    "ValueChangedFcn": "editingFinished"
                    if isinstance(widget, Q.QLineEdit)
                    else "currentRowChanged",
                }[event]
                handler = getattr(self, method)
                getattr(widget, signal).connect(
                    lambda *args, fn=handler: self.invoke(fn)
                )

    def invoke(self, fn):
        try:
            fn()
        except Exception as exc:
            logging.getLogger(__name__).exception("Callback failed")
            self.log(str(exc))
            Q.QMessageBox.warning(self, "bvGUI", str(exc))

    def startupFcn(self):
        self.log(f"Config file {self.config.path}")
        self.BVServerEditField.setText(self.config.server)
        self.features = catalog(self.config.folder / "features")
        self.NewFeatureListBox.addItems([f.name for f in self.features])
        self.new_index = -1
        table = self.UITable_DAQs
        table.setColumnCount(2)
        table.setRowCount(len(self.config.devices))
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(23)
        table.setHorizontalHeaderLabels(["DAQ", "Enabled"])
        table.horizontalHeader().setSectionResizeMode(Q.QHeaderView.Stretch)
        for i, name in enumerate(self.config.devices):
            label = Q.QTableWidgetItem(name)
            label.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            table.setItem(i, 0, label)
            item = Q.QTableWidgetItem()
            item.setCheckState(QtCore.Qt.Checked)
            item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            table.setItem(i, 1, item)
        self.UITable.setColumnCount(1)
        self.UITable.horizontalHeader().setStretchLastSection(True)
        self.ResetButtonPushed()
        self.plot = FigureCanvasQTAgg(Figure(figsize=(5, 8), layout="constrained"))
        self.plot.setWindowTitle("Online analysis")
        self.previous = None
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)

    def poll(self):
        while not self.messages.empty():
            self.log(self.messages.get())
        if self.session:
            if hasattr(self.session, "lines") and not self.displayed:
                self.ExperimentlogTextArea.setPlainText("\n".join(self.session.lines))
                self.displayed = True
            data = self.session.timeline.analysis
            if data is not None and data is not self.previous:
                self.previous = data
                self.plot.show()
                draw_analysis(self.plot.figure, data)

    def log(self, message):
        self.FeedbackListBox.addItem(time.strftime("%H:%M:%S ") + message)
        self.FeedbackListBox.setCurrentRow(self.FeedbackListBox.count() - 1)
        self.FeedbackListBox.scrollToBottom()

    def closeEvent(self, event):
        if self.busy:
            self.session.abort.set()
            event.ignore()
        else:
            self.plot.close()

    def fields(self):
        self.exp.vars = self.VariablesEditField.text()
        self.exp.seqreps = self.SequenceRepeatsEditField.text()
        self.exp.iti = self.ITIEditField.text()
        self.exp.pauseafterpreload = self.PauseafterpreloadEditField.text()

    def load(self, exp, name):
        self.exp = exp
        self.filename = name
        for widget, value in [
            (self.VariablesEditField, exp.vars),
            (self.SequenceRepeatsEditField, exp.seqreps),
            (self.ITIEditField, exp.iti),
            (self.PauseafterpreloadEditField, exp.pauseafterpreload),
        ]:
            widget.setText(value)
        self.refresh()

    def refresh(self, i=-1, j=-1):
        with (
            QtCore.QSignalBlocker(self.StimulusListBox),
            QtCore.QSignalBlocker(self.FeatureListBox),
            QtCore.QSignalBlocker(self.UITable),
        ):
            self.StimulusListBox.clear()
            self.StimulusListBox.addItems(
                [str(n + 1) for n in range(len(self.exp.stims))]
            )
            self.StimulusListBox.setCurrentRow(i)
            self.FeatureListBox.clear()
            self.UITable.setRowCount(0)
            self.UITable.setHorizontalHeaderLabels(["Nothing selected"])
            if i < 0:
                return
            stim = self.exp.stims[i]
            self.RepsEditField.setText(str(stim.reps))
            self.FeatureListBox.addItems(
                [f"{k}-{f.name}" for k, f in enumerate(stim.features, 1)]
            )
            self.FeatureListBox.setCurrentRow(j)
            if j < 0:
                return
            feat = stim.features[j]
            self.UITable.setHorizontalHeaderLabels([feat.name])
            self.UITable.setRowCount(len(feat.params))
            self.UITable.setVerticalHeaderLabels(list(feat.params))
            for row, val in enumerate(feat.params.values()):
                self.UITable.setItem(row, 0, Q.QTableWidgetItem(val))

    def selection(self, feature=False):
        i = self.StimulusListBox.currentRow()
        j = self.FeatureListBox.currentRow()
        if i < 0 or (feature and j < 0):
            raise ValueError("Select a feature" if feature else "Select a stimulus")
        return i, j

    def StimulusListBoxValueChanged(self):
        self.refresh(self.StimulusListBox.currentRow())

    def FeatureListBoxValueChanged(self):
        self.refresh(*self.selection())

    def NewFeatureListBoxValueChanged(self):
        self.new_index = self.NewFeatureListBox.currentRow()

    def NewButtonPushed(self):
        self.load(Experiment(), self.filename)

    def VariablesEditFieldValueChanging(self):
        self.exp.vars = self.VariablesEditField.text()

    def VariablesEditFieldValueChanged(self):
        self.VariablesEditFieldValueChanging()

    def Rewardv1ButtonPushed(self):
        pass  # Empty in App Designer.

    def RepsEditFieldValueChanging(self):
        i = self.StimulusListBox.currentRow()
        value = self.RepsEditField.text()
        if i >= 0 and value.isdigit():
            self.exp.stims[i].reps = int(value)

    def ButtonAddStimPushed(self):
        self.exp.stims.append(Stim(reps=int(self.RepsEditField.text())))
        self.refresh(len(self.exp.stims) - 1)

    def ButtonRemoveStimPushed(self):
        del self.exp.stims[self.selection()[0]]
        self.refresh()

    def CopyButtonPushed(self):
        self.exp.stims.append(deepcopy(self.exp.stims[self.selection()[0]]))
        self.refresh(len(self.exp.stims) - 1)

    def ButtonAddFeaturePushed(self):
        if self.new_index < 0:
            return
        i, _ = self.selection()
        features = self.exp.stims[i].features
        features.append(deepcopy(self.features[self.new_index]))
        self.refresh(i, len(features) - 1)

    def ButtonRemoveFeaturePushed(self):
        i, j = self.selection(True)
        del self.exp.stims[i].features[j]
        self.refresh(i)

    def FeatCopyButtonPushed(self):
        i, j = self.selection(True)
        features = self.exp.stims[i].features
        # The source assigns at currentFeature+1, replacing that slot if present.
        features[j + 1 : j + 2] = [deepcopy(features[j])]
        self.refresh(i)

    def UITableCellEdit(self):
        i, j = self.selection(True)
        params = self.exp.stims[i].features[j].params
        for row, k in enumerate(params):
            params[k] = self.UITable.item(row, 0).text()

    def LoadButtonPushed(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Load", str(self.config.folder / "stimsets"), "Stimulus sets (*.mat)"
        )
        if path:
            self.load(Experiment.load(path), Path(path).stem)

    def SaveButtonPushed(self):
        self.fields()
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "Save", str(self.config.folder / "stimsets"), "Stimulus sets (*.mat)"
        )
        if path:
            self.exp.save(path if path.endswith(".mat") else path + ".mat")

    def ImportSchemaButtonPushed(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self,
            "Select opto schema",
            r"\\AR-LAB-NAS1\DataServer\opto_schemas",
            "Schema (*.yaml *.yml)",
        )
        if path:
            self.load(import_schema(path), Path(path).parent.name + "_bvgui")

    def SavesettingsButtonPushed(self):
        self.config.server = self.BVServerEditField.text()
        self.config.save()

    def BuildSetButtonPushed(self):
        base, ok = Q.QInputDialog.getInt(
            self, "Build set", "Base stimulus", 1, 1, len(self.exp.stims)
        )
        if not ok:
            return
        features, ok = Q.QInputDialog.getText(self, "Build set", "Feature numbers")
        if not ok:
            return
        indices = vector(features)
        if not all(i.is_integer() for i in indices):
            raise ValueError("Use integer indices")
        replace = (
            Q.QMessageBox.question(self, "Build set", "Replace base stimulus?")
            == Q.QMessageBox.Yes
        )
        axes = {}
        while True:
            key, ok = Q.QInputDialog.getText(self, "Build set", "Parameter name")
            if not ok:
                return
            values, ok = Q.QInputDialog.getText(
                self, "Build set", "Values (x,y,z or x:increment:z)"
            )
            if not ok:
                return
            axes[key] = vector(values)
            choice = Q.QMessageBox.question(
                self,
                "Build set",
                "Add another parameter?",
                Q.QMessageBox.Yes | Q.QMessageBox.No | Q.QMessageBox.Cancel,
            )
            if choice == Q.QMessageBox.Cancel:
                return
            if choice == Q.QMessageBox.No:
                break
        self.exp.build(base, list(map(int, indices)), axes, replace)
        self.refresh()

    def LogButtonPushed(self):
        if self.last_log and self.last_log.exists():
            QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(str(self.last_log))
            )
        else:
            self.log("No experiment log is available for this session.")

    def ResetButtonPushed(self):
        for button, label in [(self.RunButton, "Run"), (self.TestStimBtn, "Test")]:
            button.setText(label)
            button.setEnabled(True)
            button.setStyleSheet("background: lime; color: black")
        if self.session:
            self.session.abort.clear()

    def RunButtonPushed(self):
        if self.busy:
            self.session.abort.set()
            self.RunButton.setText("Aborting...")
            self.RunButton.setEnabled(False)
            self.log("Aborting...")
            return
        animal = self.AnimalIDEditField.text().strip()
        validate_animal(animal)
        self.AnimalIDEditField.setText(animal)
        dialog = Q.QDialog(self)
        dialog.setWindowTitle("Experiment info")
        layout = Q.QFormLayout(dialog)
        description = Q.QLineEdit(self.filename)
        user = Q.QComboBox()
        user.addItems(USERS if self.last_user else [""] + USERS)
        user.setCurrentText(self.last_user)
        layout.addRow("Description", description)
        layout.addRow("User", user)
        buttons = Q.QDialogButtonBox(Q.QDialogButtonBox.Ok | Q.QDialogButtonBox.Cancel)
        buttons.accepted.connect(
            lambda: (
                dialog.accept()
                if user.currentText()
                else Q.QMessageBox.warning(dialog, "User required", "Select a user")
            )
        )
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if not dialog.exec():
            return
        self.last_user = user.currentText()
        devices = [
            name
            for i, name in enumerate(self.config.devices)
            if self.UITable_DAQs.item(i, 1).checkState() == QtCore.Qt.Checked
        ]
        self.execute(
            False,
            animal,
            self.last_user,
            description.text(),
            self.filename,
            self.RandomiseCheckBox.isChecked(),
            self.PreBlankText.text(),
            devices,
        )

    def TestStimBtnButtonPushed(self):
        if not self.busy:
            self.execute(
                True, self.selection()[0] + 1, self.AnimalIDEditField.text().strip()
            )

    def execute(self, test, *args):
        self.fields()
        self.config.server = self.BVServerEditField.text()
        self.session = session = Session(deepcopy(self.config), self.messages.put)
        self.displayed = False
        self.busy = True
        button = self.TestStimBtn if test else self.RunButton
        button.setText("Running" if test else "Abort")
        button.setStyleSheet("background: red; color: black")
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:

                def work(fn, *params):
                    future = pool.submit(fn, *params)
                    while not future.done():
                        Q.QApplication.processEvents()
                        time.sleep(0.01)
                    self.poll()
                    return future.result()

                work(session.test if test else session.run, deepcopy(self.exp), *args)
                if test:
                    return
                self.last_log = session.log_path
                if not session.start_failed:
                    while True:
                        try:
                            work(session.sync)
                            break
                        except TimeoutError:
                            if (
                                Q.QMessageBox.question(
                                    self,
                                    "Bonvision sync",
                                    "No reply after 30 seconds. Keep waiting?",
                                    Q.QMessageBox.Yes | Q.QMessageBox.No,
                                    Q.QMessageBox.No,
                                )
                                == Q.QMessageBox.Yes
                            ):
                                continue
                            break
                        except Exception as exc:
                            logging.getLogger(__name__).exception(
                                "Bonvision sync failed"
                            )
                            self.log(str(exc))
                            break
                self.log(f"Experiment complete - {session.exp_id}")
                comment, discard = self.final_comment()
                lines = self.ExperimentlogTextArea.toPlainText().split("\n")
                work(session.finish, lines, comment, discard)
                self.ExperimentlogTextArea.setPlainText("\n".join(lines[:-1]))
        finally:
            self.busy = False
            self.ResetButtonPushed()

    def final_comment(self):
        dlg = Q.QDialog(self)
        dlg.setWindowTitle("Experiment complete")
        layout = Q.QFormLayout(dlg)
        comment = Q.QLineEdit()
        layout.addRow("Final comments", comment)
        buttons = Q.QDialogButtonBox(
            Q.QDialogButtonBox.Save
            | Q.QDialogButtonBox.Discard
            | Q.QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)

        def confirm():
            if (
                Q.QMessageBox.question(
                    dlg,
                    "Discard",
                    "Mark experiment for deletion?",
                    Q.QMessageBox.Yes | Q.QMessageBox.No,
                    Q.QMessageBox.No,
                )
                == Q.QMessageBox.Yes
            ):
                dlg.done(2)

        buttons.button(Q.QDialogButtonBox.Discard).clicked.connect(confirm)
        layout.addRow(buttons)
        result = dlg.exec()
        return (comment.text() if result else "", result == 2)

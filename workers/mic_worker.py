from PyQt6.QtCore import QObject, pyqtSignal


class MicWorker(QObject):
    text_ready = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, stt, duration=5):
        super().__init__()
        self.stt = stt
        self.duration = duration

    def run(self):
        try:
            text = self.stt.listen(self.duration)

            if text:
                self.text_ready.emit(text)
            else:
                self.error_occurred.emit("No speech detected.")

        except Exception as e:
            self.error_occurred.emit(str(e))

        finally:
            self.finished.emit()
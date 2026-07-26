import sys
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QPalette, QColor
from PyQt6.QtCore import Qt

print("Step 1: Importing Dashboard...")
from ui.dashboard import DashboardWindow
print("Step 2: Dashboard imported successfully")


def build_dark_palette():
    palette = QPalette()

    palette.setColor(QPalette.ColorRole.Window, QColor(10, 10, 15))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(220, 220, 230))
    palette.setColor(QPalette.ColorRole.Base, QColor(18, 18, 26))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(28, 28, 38))
    palette.setColor(QPalette.ColorRole.Text, QColor(220, 220, 230))
    palette.setColor(QPalette.ColorRole.Button, QColor(28, 28, 38))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(220, 220, 230))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(0, 180, 255))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(10, 10, 15))

    return palette


def main():
    print("Step 3: Creating QApplication")

    app = QApplication(sys.argv)

    app.setApplicationName("Jarvis")
    app.setStyle("Fusion")
    app.setPalette(build_dark_palette())

    print("Step 4: Creating DashboardWindow")

    window = DashboardWindow()

    print("Step 5: DashboardWindow created")

    window.showFullScreen()

    print("Step 6: Window shown")

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
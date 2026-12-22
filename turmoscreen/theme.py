"""The app's own dark look: one palette and one style sheet, the same on every platform."""
from PySide6.QtGui import QColor, QPalette

ACCENT, MINT = "#D97757", "#68D8B0"
WINDOW, SIDE, CARD, FIELD, LINE = "#131318", "#0E0E12", "#1C1C23", "#26262F", "#33333E"
TEXT, DIM = "#F1F0F5", "#9593A3"

SHEET = f"""
QWidget#root, QWidget#main, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {WINDOW}; }}
QWidget#side {{ background: {SIDE}; border-right: 1px solid {CARD}; }}
QFrame#bar {{ background: {CARD}; border-radius: 12px; }}
QLabel#title {{ font-size: 17px; font-weight: 600; }}
QLabel#hint {{ color: {DIM}; }}
QLineEdit, QPlainTextEdit {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 8px; padding: 6px 9px;
    selection-background-color: {ACCENT}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QPushButton {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ background: {LINE}; }}
QPushButton:pressed, QPushButton:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton:disabled {{ color: {DIM}; }}
QToolButton {{ background: transparent; border: none; border-radius: 8px; padding: 6px; }}
QToolButton:hover {{ background: {LINE}; }}
QToolButton:checked {{ background: {FIELD}; border: 1px solid {ACCENT}; }}
QCheckBox::indicator, QListWidget::indicator {{ width: 14px; height: 14px; border-radius: 4px; border: 1px solid #5A5968;
    background: {WINDOW}; }}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QCheckBox::indicator:disabled {{ border-color: {LINE}; }}
QGroupBox {{ background: {CARD}; border: none; border-radius: 12px; margin-top: 26px; padding: 12px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 4px; top: 4px; color: {DIM}; font-weight: 600; }}
QListWidget {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 8px; outline: none; }}
QListWidget#modes, QListWidget#gallery {{ background: transparent; border: none; }}
QListWidget#modes::item {{ padding: 0 10px; border-radius: 8px; margin: 1px 0; }}
QListWidget#modes::item:hover:!selected {{ background: {CARD}; }}
QListWidget#modes::item:selected {{ background: {ACCENT}; color: white; }}
QListWidget#modes::item:disabled {{ color: {DIM}; background: transparent; padding: 10px 10px 0 10px; }}
QListWidget#gallery::item {{ background: {CARD}; border-radius: 14px; padding: 10px; margin: 6px; }}
QListWidget#gallery::item:hover {{ background: {FIELD}; }}
QListWidget#gallery::item:selected {{ background: {FIELD}; border: 2px solid {ACCENT}; color: {TEXT}; }}
QDialog#palette {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; }}
QDialog#palette QListWidget {{ background: transparent; border: none; }}
QDialog#palette QListWidget::item {{ padding: 8px 10px; border-radius: 8px; }}
QDialog#palette QListWidget::item:selected {{ background: {ACCENT}; color: white; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {LINE}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {TEXT}; }}
QScrollBar:vertical {{ width: 10px; background: transparent; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QSplitter::handle {{ background: transparent; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QMenu {{ background: {CARD}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT}; color: white; }}
"""


def apply(app):
    app.setStyle("Fusion")
    p, role = QPalette(), QPalette.ColorRole
    for r, c in ((role.Window, WINDOW), (role.WindowText, TEXT), (role.Base, FIELD), (role.AlternateBase, CARD),
                 (role.Text, TEXT), (role.Button, FIELD), (role.ButtonText, TEXT), (role.BrightText, "#FFFFFF"),
                 (role.Highlight, ACCENT), (role.HighlightedText, "#FFFFFF"), (role.ToolTipBase, CARD),
                 (role.ToolTipText, TEXT), (role.PlaceholderText, DIM), (role.Link, MINT)):
        p.setColor(r, QColor(c))
    for r in (role.Text, role.WindowText, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor("#66646F"))
    app.setPalette(p)
    app.setStyleSheet(SHEET)

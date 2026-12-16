"""Shared theme tokens, widget styles, and local outline icons."""

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette, QPixmap


TOKENS = (
    "background sidebar panel elevated input hover border strong text secondary muted "
    "accent accent_hover pressed indigo periwinkle selected success warning danger info"
).split()
DARK = dict(zip(TOKENS, (
    "#0B101B #101624 #151D2D #1D2739 #0F1726 #222E43 #293449 #36445C "
    "#F1F5F9 #94A3B8 #64748B #4F7DF3 #638DF7 #3B65D9 #6366F1 #818CF8 "
    "#202E4D #34D399 #FBBF24 #F87171 #60A5FA"
).split()))
LIGHT = dict(zip(TOKENS, (
    "#F4F6FA #FFFFFF #FFFFFF #F8FAFC #FFFFFF #EEF2F8 #E2E8F0 #CBD5E1 "
    "#172033 #475569 #64748B #4F7DF3 #416DE5 #345AC7 #6366F1 #6366D9 "
    "#E8EEFF #047857 #B45309 #DC2626 #2563EB"
).split()))


def ui_font():
    font = QFont()
    installed = QFontDatabase.families()
    families = [name for name in ("Inter", "Segoe UI", "DejaVu Sans") if name in installed]
    if families:
        font.setFamilies(families)
    font.setPointSize(10)
    return font


def palette(colors):
    result = QPalette()
    for role, token in {
        QPalette.Window: "background", QPalette.WindowText: "text",
        QPalette.Base: "input", QPalette.AlternateBase: "elevated",
        QPalette.Text: "text", QPalette.Button: "elevated", QPalette.ButtonText: "text",
        QPalette.Highlight: "selected", QPalette.HighlightedText: "text",
        QPalette.ToolTipBase: "panel", QPalette.ToolTipText: "text",
        QPalette.PlaceholderText: "secondary", QPalette.Link: "info",
    }.items():
        result.setColor(role, QColor(colors[token]))
    for role in (QPalette.WindowText, QPalette.ButtonText, QPalette.Text):
        result.setColor(QPalette.Disabled, role, QColor(colors["muted"]))
    return result


def stylesheet(c):
    return f"""
QMainWindow, QStackedWidget, QWidget#AnalysisScrollContent {{ background: {c['background']}; }}
QLabel {{ background: transparent; color: {c['text']}; }}
QFrame#Sidebar, QMenuBar {{ background: {c['sidebar']}; }}
QFrame#Sidebar {{ border-right: 1px solid {c['border']}; }}
QFrame#Toolbar, QFrame#AnalysisPanel, QFrame#FilterBar, QFrame#DatasetCard, QLabel[caseSummary="true"] {{
    background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 8px;
}}
QLabel[caseSummary="true"] {{ padding: 12px; }}
QFrame#Card {{ background: {c['elevated']}; border: 1px solid {c['border']}; border-radius: 9px; }}
QLabel#Brand {{ font-size: 15px; font-weight: 700; }}
QLabel#PageTitle {{ font-size: 24px; font-weight: 600; }}
QLabel#CardValue {{ font-size: 28px; font-weight: 600; }}
QLabel#CardTitle, QLabel#SectionTitle, QLabel#EmptyHeading {{ font-weight: 600; }}
QLabel#SectionTitle {{ font-size: 15px; }}
QLabel[support="true"], QLabel#CardSub {{ color: {c['secondary']}; font-size: 12px; }}
QPushButton, QToolButton {{
    min-height: 32px; padding: 0px 12px; border-radius: 6px;
    background: {c['elevated']}; color: {c['text']}; border: 1px solid {c['strong']}; font-weight: 600;
}}
QPushButton:hover, QToolButton:hover {{ background: {c['hover']}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {c['selected']}; }}
QPushButton:disabled {{ color: {c['muted']}; border-color: {c['border']}; }}
QPushButton[primary="true"] {{ background: {c['accent']}; color: #090E1B; border-color: {c['accent']}; }}
QPushButton[primary="true"]:hover {{ background: {c['accent_hover']}; }}
QPushButton[primary="true"]:pressed {{ background: {c['pressed']}; color: white; }}
QPushButton[primary="true"]:disabled {{ background: {c['elevated']}; color: {c['muted']}; border-color: {c['border']}; }}
QPushButton[tertiary="true"] {{ background: transparent; border-color: transparent; color: {c['secondary']}; }}
QPushButton#SidebarToggle {{ min-width: 32px; max-width: 32px; padding: 0; }}
QPushButton[nav="true"] {{ min-height: 34px; text-align: left; padding: 2px 8px; background: transparent; border: 1px solid transparent; color: {c['secondary']}; }}
QPushButton[nav="true"]:hover {{ background: {c['hover']}; }}
QPushButton[nav="true"]:checked {{ background: {c['selected']}; color: {c['text']}; border-left: 3px solid {c['accent']}; }}
QPushButton:focus, QToolButton:focus, QComboBox:focus {{
    border: 1px solid {c['accent']};
}}
QComboBox {{
    min-height: 27px; padding: 0px 7px; border-radius: 6px;
    background: {c['input']}; color: {c['text']}; border: 1px solid {c['strong']};
}}
QLineEdit#TableSearch, QLineEdit[analysisInput="true"] {{
    min-height: 34px; padding: 0px 12px; border-radius: 6px;
    background: {c['input']}; color: {c['text']}; border: 1px solid {c['strong']};
}}
QLineEdit#TableSearch:focus, QLineEdit[analysisInput="true"]:focus {{
    border-color: {c['accent']};
}}
QLineEdit#TableSearch:disabled, QLineEdit[analysisInput="true"]:disabled {{
    color: {c['muted']};
}}
QFrame#NumericInput {{
    background: {c['input']}; border: 1px solid {c['strong']}; border-radius: 6px;
}}
QFrame#NumericInput[editing="true"] {{
    border-color: {c['accent']};
}}
QFrame#NumericInput QLineEdit {{
    padding: 0; margin: 0; border: none; background: transparent; color: {c['text']};
}}
QFrame#NumericInput QLineEdit:disabled {{
    color: {c['muted']};
}}
QPushButton#NumericStep {{
    min-height: 0; padding: 0; border: none; border-radius: 0;
    border-left: 1px solid {c['border']}; background: {c['elevated']};
    color: {c['text']}; font-size: 16px;
}}
QPushButton#NumericStep[trailingStep="true"] {{
    border-top-right-radius: 5px; border-bottom-right-radius: 5px;
}}
QPushButton#NumericStep:hover {{
    background: {c['hover']};
}}
QPushButton#NumericStep:pressed {{
    background: {c['selected']};
}}
QPushButton#NumericStep:disabled {{
    background: {c['input']}; color: {c['muted']};
}}
QCheckBox, QMenuBar {{ color: {c['text']}; }}
QComboBox QAbstractItemView, QMenu {{
    background: {c['panel']}; color: {c['text']}; border: 1px solid {c['strong']}; selection-background-color: {c['selected']};
}}
QListWidget#ActivitySelection, QPlainTextEdit {{
    background: {c['input']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 6px;
    selection-background-color: {c['selected']};
}}
QListWidget#ActivitySelection::item {{ min-height: 25px; padding: 1px 7px; }}
QTabWidget#SublogResults::pane {{ border: 1px solid {c['border']}; border-radius: 6px; }}
QTabWidget#SublogResults QTabBar::tab {{
    background: {c['panel']}; color: {c['secondary']}; padding: 7px 12px;
    border: 1px solid {c['border']}; border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabWidget#SublogResults QTabBar::tab:selected {{ background: {c['elevated']}; color: {c['text']}; }}
QTabWidget#SublogResults QTabBar::tab:disabled {{ color: {c['muted']}; }}
QTableView {{ background: {c['panel']}; color: {c['text']}; alternate-background-color: {c['elevated']}; border: none; }}
QTableView::item {{ padding: 3px 10px; border-bottom: 1px solid {c['border']}; }}
QTableView::item:hover {{ background: {c['hover']}; }}
QTableView::item:selected {{ background: {c['selected']}; }}
QHeaderView::section {{ background: {c['elevated']}; padding: 8px 10px; color: {c['secondary']}; border: 0; border-bottom: 1px solid {c['strong']}; font-weight: 600; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {c['accent']}; }}
QScrollBar:vertical {{ background: {c['input']}; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: {c['input']}; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {c['strong']}; border-radius: 4px; min-width: 24px; min-height: 24px; }}
QScrollBar::handle:hover {{ background: {c['secondary']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {c['sidebar']}; color: {c['secondary']}; }}
QProgressBar {{ border: 1px solid {c['border']}; border-radius: 3px; background: {c['input']}; }}
QProgressBar::chunk {{ background: {c['accent']}; }}
QToolTip {{ color: {c['text']}; background: {c['panel']}; border: 1px solid {c['strong']}; }}
"""


ICON_PATHS = {
    "search": "M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12z M14.5 14.5L20 20",
    "overview": "M3 3h8v8H3z M14 3h7v8h-7z M3 14h8v7H3z M14 14h7v7h-7z",
    "filter": "M3 4h18l-7 8v6l-4 2v-8z",
    "rework": "M20 7h-13a4 4 0 0 0 0 8h2 M17 4l3 3-3 3 M4 17h13a4 4 0 0 0 0-8h-2 M7 14l-3 3 3 3",
    "sequence": "M3 7h5v5H3z M16 12h5v5h-5z M8 9h4v6h4",
    "duration": "M4 20V4 M4 20h16 M8 16v-4 M13 16V8 M18 16V5",
    "cases": "M5 3h10l4 4v14H5z M9 10h6 M9 14h6 M9 18h4",
    "graph": "M2 9h5v6H2z M17 3h5v5h-5z M17 16h5v5h-5z M7 12h5V5h5 M12 12v6h5",
    "sidebar": "M3 4h18v16H3z M9 4v16",
    "theme": "M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z",
    "sun": "M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8 M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l2 2 M17 17l2 2 M5 19l2-2 M17 7l2-2",
}


def icon(name, colors):
    result = QIcon()
    for mode, token in ((QIcon.Normal, "secondary"), (QIcon.Disabled, "muted"), (QIcon.Active, "text")):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 24 24">'
            f'<path d="{ICON_PATHS[name]}" fill="none" stroke="{colors[token]}" '
            'stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/></svg>'
        )
        pixmap = QPixmap()
        pixmap.loadFromData(svg.encode(), "SVG")
        result.addPixmap(pixmap, mode)
    return result

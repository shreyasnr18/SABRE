# app/classic_theme.py
"""
SABRE Classic 3D Workstation Desktop Theme
Authentic 3D beveled styling referencing Windows Classic, Windows 98,
Windows 3.1 Program Manager, and NeXTSTEP OpenStep.
Features razor-sharp 0px borders, raised push buttons, and sunken viewports.
"""

CLASSIC_WORKSTATION_QSS = """
/* Universal Reset & Font */
* {
    font-family: 'Tahoma', 'MS Sans Serif', 'Segoe UI', sans-serif;
    font-size: 9pt;
    border-radius: 0px !important;
}

/* Master Window & Dialog Canvas */
QMainWindow, QDialog, QWidget#centralWidget {
    background-color: #D4D0C8;
    color: #000000;
}

/* Menu Bar */
QMenuBar {
    background-color: #D4D0C8;
    border-bottom: 1px solid #808080;
    color: #000000;
}

QMenuBar::item {
    background: transparent;
    padding: 3px 8px;
    color: #000000;
}

QMenuBar::item:selected {
    background-color: #000080;
    color: #FFFFFF;
}

QMenu {
    background-color: #D4D0C8;
    border: 2px solid;
    border-color: #FFFFFF #404040 #404040 #FFFFFF;
    color: #000000;
    padding: 2px;
}

QMenu::item {
    padding: 3px 20px 3px 20px;
}

QMenu::item:selected {
    background-color: #000080;
    color: #FFFFFF;
}

QMenu::separator {
    height: 2px;
    background-color: #808080;
    border-bottom: 1px solid #FFFFFF;
    margin: 3px 2px;
}

/* Push Buttons (Classic 3D Raised Bevel) */
QPushButton {
    background-color: #D4D0C8;
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #404040;
    border-bottom: 2px solid #404040;
    color: #000000;
    padding: 4px 12px;
    font-weight: normal;
    min-height: 18px;
}

QPushButton:hover {
    background-color: #DDD9D1;
}

QPushButton:pressed {
    background-color: #C0C0C0;
    border-top: 2px solid #404040;
    border-left: 2px solid #404040;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
    padding: 5px 11px 3px 13px;
    font-weight: bold;
}

QPushButton:checked {
    background-color: #C0C0C0;
    border-top: 2px solid #404040;
    border-left: 2px solid #404040;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
    padding: 5px 11px 3px 13px;
    font-weight: bold;
}

QPushButton:focus {
    outline: 1px dotted #000000;
}

QPushButton:disabled {
    color: #808080;
    border-top: 2px solid #E0E0E0;
    border-left: 2px solid #E0E0E0;
    border-right: 2px solid #808080;
    border-bottom: 2px solid #808080;
}

/* Group Boxes (Classic 2px Groove) */
QGroupBox {
    border: 2px groove #FFFFFF;
    margin-top: 10px;
    font-weight: bold;
    color: #000000;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 8px;
    padding: 0 4px;
    background-color: #D4D0C8;
}

/* Combo Boxes */
QComboBox {
    background-color: #FFFFFF;
    border-top: 2px solid #808080;
    border-left: 2px solid #808080;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
    padding: 2px 4px;
    color: #000000;
    min-height: 20px;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border-left: 1px solid #808080;
    background-color: #D4D0C8;
    border-top: 1px solid #FFFFFF;
    border-right: 1px solid #404040;
    border-bottom: 1px solid #404040;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 2px solid #404040;
    selection-background-color: #000080;
    selection-color: #FFFFFF;
}

/* Input Fields (Classic 3D Sunken) */
QLineEdit {
    background-color: #FFFFFF;
    border-top: 2px solid #808080;
    border-left: 2px solid #808080;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
    color: #000000;
    padding: 2px 4px;
}

QLineEdit:focus {
    border-top: 2px solid #000000;
    border-left: 2px solid #000000;
}

/* Data Grids & Tables (Classic 3D Data Views) */
QTableWidget, QTreeWidget {
    background-color: #FFFFFF;
    border-top: 2px solid #808080;
    border-left: 2px solid #808080;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
    gridline-color: #D4D0C8;
    color: #000000;
    selection-background-color: #000080;
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: #D4D0C8;
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #404040;
    border-bottom: 2px solid #404040;
    padding: 3px 6px;
    font-weight: bold;
    color: #000000;
}

/* Tab Widgets (Classic Folder Tabs) */
QTabWidget::pane {
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #404040;
    border-bottom: 2px solid #404040;
    background-color: #D4D0C8;
}

QTabBar::tab {
    background-color: #D4D0C8;
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #404040;
    padding: 4px 10px;
    margin-right: 2px;
    color: #000000;
}

QTabBar::tab:selected {
    background-color: #D4D0C8;
    border-bottom: 2px solid #D4D0C8;
    font-weight: bold;
    margin-bottom: -2px;
}

/* Status Bar */
QStatusBar {
    background-color: #D4D0C8;
    color: #000000;
    border-top: 1px solid #808080;
}

QStatusBar::item {
    border-top: 1px solid #808080;
    border-left: 1px solid #808080;
    border-right: 1px solid #FFFFFF;
    border-bottom: 1px solid #FFFFFF;
    padding: 2px 6px;
}

/* Scroll Bars (Classic 3D) */
QScrollBar:vertical {
    background-color: #D4D0C8;
    width: 16px;
    border: none;
}

QScrollBar::handle:vertical {
    background-color: #D4D0C8;
    border-top: 1px solid #FFFFFF;
    border-left: 1px solid #FFFFFF;
    border-right: 1px solid #404040;
    border-bottom: 1px solid #404040;
    min-height: 20px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    background-color: #D4D0C8;
    border-top: 1px solid #FFFFFF;
    border-left: 1px solid #FFFFFF;
    border-right: 1px solid #404040;
    border-bottom: 1px solid #404040;
    height: 16px;
}

/* Splitter */
QSplitter::handle {
    background-color: #D4D0C8;
}
"""


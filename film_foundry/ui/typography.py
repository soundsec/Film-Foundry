"""Desktop text roles and logical UI measurements, before Qt's display scaling."""

import sys

from PySide6 import QtGui, QtWidgets


UI_SIZES = {"standard": 1.0, "large": 1.2}
_ROLES = {
    "body": (13, QtGui.QFont.Weight.Normal),
    "caption": (11, QtGui.QFont.Weight.Normal),
    "label": (13, QtGui.QFont.Weight.DemiBold),
    "heading": (18, QtGui.QFont.Weight.DemiBold),
    "title": (22, QtGui.QFont.Weight.DemiBold),
}
_JAPANESE_FAMILIES = (
    "Yu Gothic UI", "Meiryo UI", "Meiryo", "Yu Gothic", "MS UI Gothic", "MS Gothic",
    "Hiragino Sans", "Noto Sans CJK JP", "Noto Sans JP",
)


def ui_px(value: int) -> int:
    app = QtWidgets.QApplication.instance()
    scale = app.property("film_foundry_ui_scale") if app is not None else None
    return round(value * (scale if scale is not None else 1.0))


def ui_font(role: str = "body", base=None) -> QtGui.QFont:
    font = QtGui.QFont(base if base is not None else QtWidgets.QApplication.font())
    font.setPixelSize(role_size(role))
    font.setWeight(_ROLES[role][1])
    return font


def role_size(role: str) -> int:
    return ui_px(_ROLES[role][0])


def update_typography_language(language: str) -> None:
    app = QtWidgets.QApplication.instance()
    if not isinstance(app, QtWidgets.QApplication):
        return
    families = app.property("film_foundry_default_font_families")
    if not families:
        return
    if language.split("_", 1)[0] == "ja":
        available = QtGui.QFontDatabase.families()
        japanese = next((family for family in _JAPANESE_FAMILIES if family in available), None)
        if japanese:
            families = [japanese, *(family for family in families if family != japanese)]
    font = app.font()
    if font.families() != families:
        font.setFamilies(families)
        app.setFont(font)


def initialize_typography(app: QtWidgets.QApplication) -> None:
    if app.property("film_foundry_ui_scale") is not None:
        return
    from film_foundry.ui.i18n import current_language
    from film_foundry.ui.preferences import load_preferences

    size = load_preferences().get("ui_size", "standard")
    app.setProperty("film_foundry_ui_scale", UI_SIZES[size])
    font = ui_font()
    if sys.platform == "win32":
        available = QtGui.QFontDatabase.families()
        for family in ("Microsoft YaHei UI", "Microsoft YaHei"):
            if family in available:
                font.setFamily(family)
                break
    app.setProperty("film_foundry_default_font_families", font.families() or [font.family()])
    app.setFont(font)
    update_typography_language(current_language())

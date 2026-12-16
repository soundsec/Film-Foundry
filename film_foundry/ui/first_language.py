"""Choose a display language before constructing the first desktop workspace."""
import json

from film_foundry.ui.i18n import available_languages, current_language, language_label, set_language
from film_foundry.ui.preferences import preferences_path, save_preferences
from film_foundry.ui.qt import QtCore, QtWidgets, _application


class LanguageDialog(QtWidgets.QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Film Foundry')
        layout=QtWidgets.QVBoxLayout(self)
        heading=QtWidgets.QLabel('界面语言 / Display language')
        heading.setObjectName('pageTitle')
        layout.addWidget(heading)
        self.languages=QtWidgets.QListWidget()
        self.languages.setAccessibleName(heading.text())
        layout.addWidget(self.languages)
        codes=available_languages()
        for code in codes:
            item=QtWidgets.QListWidgetItem(language_label(code,display_language=code))
            item.setData(QtCore.Qt.ItemDataRole.UserRole,code)
            self.languages.addItem(item)
        self.languages.setCurrentRow(codes.index(current_language()))
        self.confirm=QtWidgets.QPushButton('继续 / Continue')
        def update_button():
            code=self.languages.currentItem().data(QtCore.Qt.ItemDataRole.UserRole)
            self.confirm.setText({'zh_CN':'继续 / Continue','en_US':'Continue','fr_FR':'Continuer',
                                  'ja_JP':'続ける','de_DE':'Weiter'}.get(code,'Continue'))
        self.languages.currentItemChanged.connect(update_button)
        update_button()
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.accept)
        self.languages.itemDoubleClicked.connect(self.accept)
        layout.addWidget(self.confirm)
        self.languages.ensurePolished()
        rows = sum(self.languages.sizeHintForRow(row) for row in range(min(len(codes), 6)))
        self.languages.setFixedHeight(rows + 2*self.languages.frameWidth())
        line=self.fontMetrics().lineSpacing()
        # Use the widest actual label, including the translation marker, before laying out rows.
        width=max(self.languages.sizeHintForColumn(0),max(
            self.languages.fontMetrics().horizontalAdvance(self.languages.item(i).text())
            for i in range(len(codes))))
        limit=self.screen().availableGeometry().width()-2*line
        self.resize(min(limit,max(line*22,width+5*line)),self.sizeHint().height())


def initialize_language():
    path=preferences_path()
    try:
        settings=json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(settings,dict) and settings.get('language') in available_languages():
            return True
    except (OSError,ValueError):
        pass
    app=_application()
    dialog=LanguageDialog()
    if dialog.exec()!=QtWidgets.QDialog.DialogCode.Accepted:
        return False
    code=dialog.languages.currentItem().data(QtCore.Qt.ItemDataRole.UserRole)
    try:
        save_preferences(language=code)
    except OSError as exc:
        QtWidgets.QMessageBox.warning(dialog,'Film Foundry',str(exc))
        return False
    set_language(code)
    return True

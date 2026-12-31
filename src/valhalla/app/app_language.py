from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QTranslator

from src.valhalla import language
from src.valhalla.models.settings import SYSTEM_LANGUAGE

# Qt translates its own text, such as the Save and Cancel buttons. It doesn't keep the translator alive.
_qt_translator = None


def apply(choice: str) -> bool:
    """Returns whether Qt's own text is available in that language too."""
    global _qt_translator
    code = choice if choice in language.available() else _system_language()
    language.use(code)
    if _qt_translator is not None:
        QCoreApplication.removeTranslator(_qt_translator)
        _qt_translator = None
    if code == language.ENGLISH:
        return True
    translator = QTranslator()
    if not translator.load(f"qtbase_{code}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        return False
    QCoreApplication.installTranslator(translator)
    _qt_translator = translator
    return True


def choices() -> dict:
    return {SYSTEM_LANGUAGE: language.tr("Same as Windows"), **language.available()}


def _system_language() -> str:
    # uiLanguages() is the display language. language() can be the regional format instead.
    for tag in QLocale.system().uiLanguages():
        code = tag.split("-")[0]
        if code in language.available():
            return code
    return language.ENGLISH

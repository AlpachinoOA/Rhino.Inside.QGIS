"""Logging to a rotating file in the QGIS profile and to the QGIS message log."""
import logging
import os
from logging.handlers import RotatingFileHandler

from qgis.core import Qgis, QgsApplication, QgsMessageLog

LOGGER_NAME = __package__


class _QgisHandler(logging.Handler):
    def emit(self, record):
        level = (Qgis.Critical if record.levelno >= logging.ERROR
                 else Qgis.Warning if record.levelno >= logging.WARNING else Qgis.Info)
        QgsMessageLog.logMessage(self.format(record), "Rhino.Inside", level)


def log_path() -> str:
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "rhino_inside_qgis", "logs", "plugin.log")


def configure() -> logging.Logger:
    close()  # a reload must not duplicate handlers
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    os.makedirs(os.path.dirname(log_path()), exist_ok=True)
    file_handler = RotatingFileHandler(log_path(), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(file_handler)
    logger.addHandler(_QgisHandler())
    return logger


def close() -> None:
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

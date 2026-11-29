"""User settings, stored in the QGIS profile."""
from qgis.core import QgsSettings

PREFIX = "rhino_inside_qgis/"


class Settings:
    def rhino_path(self) -> str:
        return str(QgsSettings().value(PREFIX + "rhino_system", "") or "")

    def set_rhino_path(self, value: str) -> None:
        QgsSettings().setValue(PREFIX + "rhino_system", value)

    def _get(self, key, default):
        return QgsSettings().value(PREFIX + key, default)

    def _set(self, key, value):
        QgsSettings().setValue(PREFIX + key, value)

    def settle_seconds(self) -> float:
        try:
            return min(10.0, max(0.1, float(self._get("settle_seconds", 0.3))))
        except (TypeError, ValueError):
            return 0.3

    def set_settle_seconds(self, value: float) -> None:
        self._set("settle_seconds", float(value))

    def log_level(self) -> str:
        value = str(self._get("log_level", "INFO"))
        return value if value in ("INFO", "DEBUG", "WARNING") else "INFO"

    def set_log_level(self, value: str) -> None:
        self._set("log_level", value)

    def use_rhino_plugin(self) -> bool:
        """Off by default: loading the plug-in changes the user's Rhino registration."""
        return str(self._get("use_rhino_plugin", False)).lower() in ("true", "1")

    def set_use_rhino_plugin(self, value: bool) -> None:
        self._set("use_rhino_plugin", bool(value))

    def script_folder(self) -> str:
        return str(self._get("script_folder", "") or "")

    def set_script_folder(self, value: str) -> None:
        self._set("script_folder", value)

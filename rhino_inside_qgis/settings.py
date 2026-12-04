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


    def draw_by_height(self) -> bool:
        """New links draw higher objects on top of lower ones (on unless the user switched it off)."""
        return str(self._get("draw_by_height", "true")).lower() not in ("false", "0", "no")

    def set_draw_by_height(self, value: bool) -> None:
        self._set("draw_by_height", "true" if value else "false")

    def check_updates(self) -> bool:
        return str(self._get("check_updates", "true")).lower() not in ("false", "0", "no")

    def set_check_updates(self, value: bool) -> None:
        self._set("check_updates", "true" if value else "false")

    def script_folder(self) -> str:
        return str(self._get("script_folder", "") or "")

    def set_script_folder(self, value: str) -> None:
        self._set("script_folder", value)

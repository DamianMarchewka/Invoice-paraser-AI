"""Convert printed texts one field at a time, so a bad value never loses the whole invoice."""

from typing import Any

from pydantic import TypeAdapter, ValidationError


class Fields:
    """Collects the values found for every field and the warnings about them.

    Warnings name the field only, never the value: they end up in logs and API answers.
    """

    def __init__(self) -> None:
        self.warnings: list[str] = []
        self._values: dict[str, Any] = {}
        self._conflicts: set[str] = set()

    def convert[T](self, path: str, adapter: TypeAdapter[T], text: str) -> T | None:
        """Return the value of `text`, or None with a warning if it cannot be read."""
        if not text:
            return None
        try:
            return adapter.validate_python(text)
        except ValidationError:
            self.warnings.append(f"{path}: unreadable value")
            return None

    def add[T](self, path: str, adapter: TypeAdapter[T], text: str) -> None:
        """Record a value of a field that the document can print more than once."""
        value = self.convert(path, adapter, text)
        if value is None or path in self._conflicts:
            return
        if self._values.setdefault(path, value) != value:
            del self._values[path]
            self._conflicts.add(path)
            self.warnings.append(f"{path}: conflicting values")

    def get(self, path: str) -> Any:
        return self._values.get(path)

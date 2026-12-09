from __future__ import annotations

from pathlib import Path

from .dataset import Dataset
from .excel_loader import dataset_from_excel, dataset_from_raw_xls, save_converted_dataset
from .plot_style import distinct_dataset_color, distinct_variable_color


class DatasetManager:
    def __init__(self, legacy_converter_path: str | Path):
        self.legacy_converter_path = Path(legacy_converter_path)
        self._datasets: list[Dataset] = []
        self._next_style_index = 0
        self._variable_style_indices: dict[str, int] = {}
        self._next_variable_style_index = 0

    @property
    def datasets(self) -> list[Dataset]:
        return list(self._datasets)

    def add_xlsx(self, paths: list[str | Path]) -> list[Dataset]:
        added = []
        for path in paths:
            dataset = dataset_from_excel(path)
            self._register_dataset_style(dataset)
            self._datasets.append(dataset)
            added.append(dataset)
        return added

    def add_raw_xls(self, paths: list[str | Path]) -> list[Dataset]:
        added = []
        for path in paths:
            dataset = dataset_from_raw_xls(path, self.legacy_converter_path)
            self._register_dataset_style(dataset)
            self._datasets.append(dataset)
            added.append(dataset)
        return added

    def remove_at(self, index: int) -> None:
        del self._datasets[index]

    def clear(self) -> None:
        self._datasets.clear()
        self._next_style_index = 0
        self._variable_style_indices.clear()
        self._next_variable_style_index = 0

    def get(self, index: int) -> Dataset:
        return self._datasets[index]

    def save_converted(self, index: int, output_path: str | Path) -> Path:
        return save_converted_dataset(self.get(index), output_path)

    def _register_dataset_style(self, dataset: Dataset) -> None:
        if "plot_style_index" not in dataset.metadata:
            dataset.metadata["plot_style_index"] = self._next_style_index
            self._next_style_index += 1
        style_index = int(dataset.metadata["plot_style_index"])
        # Dataset color is the primary visual identity from v0.7.4 onward.
        # Keep the metadata field stable so older project/result records remain compatible.
        dataset.metadata.setdefault("plot_color", distinct_dataset_color(style_index))

    def plot_color(self, index: int) -> str:
        """Legacy Dataset color accessor retained for older pages/records."""
        dataset = self.get(index)
        if "plot_color" not in dataset.metadata:
            self._register_dataset_style(dataset)
        return str(dataset.metadata["plot_color"])

    def plot_color_for_name(self, name: str) -> str:
        for index, dataset in enumerate(self._datasets):
            if dataset.name == name:
                return self.plot_color(index)
        return distinct_dataset_color(0)

    def variable_color(self, variable: str) -> str:
        key = str(variable)
        if key not in self._variable_style_indices:
            self._variable_style_indices[key] = self._next_variable_style_index
            self._next_variable_style_index += 1
        return distinct_variable_color(self._variable_style_indices[key])

    def variable_style_index(self, variable: str) -> int:
        self.variable_color(variable)
        return int(self._variable_style_indices[str(variable)])

    def plot_style_index(self, index: int) -> int:
        dataset = self.get(index)
        if "plot_style_index" not in dataset.metadata:
            self._register_dataset_style(dataset)
        return int(dataset.metadata["plot_style_index"])

    def export_style_state(self) -> dict:
        return {
            "next_style_index": int(self._next_style_index),
            "variable_style_indices": dict(self._variable_style_indices),
            "next_variable_style_index": int(self._next_variable_style_index),
        }

    def restore_style_state(self, state: dict | None = None) -> None:
        state = dict(state or {})
        # Dataset metadata is restored by MainWindow before this call.  Rebuild
        # the next index from the loaded metadata so newly added datasets never
        # reuse an existing visual identity.
        existing = [
            int(ds.metadata.get("plot_style_index", -1))
            for ds in self._datasets
            if str(ds.metadata.get("plot_style_index", "")).lstrip("-").isdigit()
        ]
        minimum_next = (max(existing) + 1) if existing else len(self._datasets)
        self._next_style_index = max(int(state.get("next_style_index", 0)), minimum_next)
        restored = state.get("variable_style_indices", {})
        self._variable_style_indices = {str(k): int(v) for k, v in dict(restored).items()}
        minimum_variable_next = (max(self._variable_style_indices.values()) + 1) if self._variable_style_indices else 0
        self._next_variable_style_index = max(
            int(state.get("next_variable_style_index", 0)),
            minimum_variable_next,
        )

    def plot_style_index_for_name(self, name: str) -> int:
        for index, dataset in enumerate(self._datasets):
            if dataset.name == name:
                return self.plot_style_index(index)
        return 0

    def common_columns(self, indices: list[int] | None = None) -> list[str]:
        selected = self._datasets if indices is None else [self._datasets[i] for i in indices]
        if not selected:
            return []
        common = set(selected[0].available_columns())
        for dataset in selected[1:]:
            common &= set(dataset.available_columns())
        ordered = [c for c in selected[0].available_columns() if c in common]
        return ordered

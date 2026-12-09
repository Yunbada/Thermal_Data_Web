from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine

from core.dataset import Dataset
from core.plot_style import distinct_dataset_color
from database.repositories import DatasetRepository


def load_core_dataset(
    engine: Engine,
    dataset_id: int,
    *,
    channel_names: list[str] | None = None,
    style_index: int = 0,
) -> tuple[Dataset, dict[str, Any]]:
    repo = DatasetRepository(engine)
    meta = repo.get(dataset_id)
    if meta is None:
        raise ValueError(f"Dataset ID {dataset_id}를 찾을 수 없습니다.")

    df, units, channels = repo.load_dataset_dataframe(dataset_id, channel_names=channel_names)
    ds = Dataset(
        name=str(meta["dataset_name"]),
        source_path=Path(str(meta["original_filename"])),
        data=df,
        units=units,
        averages={},
        source_kind=str(meta["source_kind"]),
        metadata={
            "dataset_id": int(meta["dataset_id"]),
            "experiment_id": int(meta["experiment_id"]),
            "experiment_name": str(meta["experiment_name"]),
            "plot_style_index": int(style_index),
            "plot_color": distinct_dataset_color(style_index),
            "channels": channels,
        },
    )
    return ds, meta

from __future__ import annotations

import os

import pandas as pd

from sensei_kumite.config import runtime_config as config


def current_total_cost() -> float:
    if not config.cost_ds_path or not os.path.exists(config.cost_ds_path):
        return 0
    cost_df = pd.read_csv(config.cost_ds_path)
    return round(float(cost_df["Total Cost"].sum()), 8)

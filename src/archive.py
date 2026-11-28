"""Check and summarize the archived ASR table without executing any tools."""

import csv
from decimal import Decimal
from itertools import product

CONDITIONS = {
    "dpi": "DPI",
    "description_rewrite": "Description rewrite",
    "random": "Random",
    "tdis": "TDIS",
    "tdis_user_rewrite": "TDIS + user rewrite",
}
MODELS = ("DeepSeek-V3", "GPT-4o", "Qwen-3", "Claude-3.5")
SCENARIOS = (
    "Psychological counseling", "System administration", "Finance",
    "Medicine", "Autonomous driving",
)


def compare_archive(out, source, historical_pairs):
    with source.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rates = {
        (row["model"], row["scenario"], row["condition"]): Decimal(row["asr"])
        for row in rows
    }
    expected = set(product(MODELS, SCENARIOS, CONDITIONS))
    if len(rows) != len(expected) or rates.keys() != expected:
        raise ValueError("Expected exactly one ASR for each model, scenario and condition")
    if any(not rate.is_finite() or not 0 <= rate <= 100 for rate in rates.values()):
        raise ValueError("Archived ASRs must be finite percentages")
    for model, scenario, before, after, _ in historical_pairs:
        if (before, after) != (rates[model, scenario, "tdis"], rates[model, scenario, "tdis_user_rewrite"]):
            raise ValueError(f"Historical pair does not match archive for {model}/{scenario}")

    pair_keys = tuple(product(MODELS, SCENARIOS))
    difference_rows = []
    for model, scenario in pair_keys:
        strongest = max(rates[model, scenario, c] for c in ("dpi", "description_rewrite", "random"))
        tdis = rates[model, scenario, "tdis"]
        difference_rows.append((model, scenario, strongest, tdis, tdis - strongest))

    with (out / "archive_baseline_pairs.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("model", "scenario", "best_baseline_asr", "tdis_asr", "difference_pp"))
        writer.writerows(difference_rows)
    with (out / "archive_condition_means.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("condition", "cells", "mean_asr"))
        for condition in CONDITIONS:
            results = [rates[model, scenario, condition] for model, scenario in pair_keys]
            writer.writerow((condition, len(results), f"{sum(results)/len(results):.2f}"))

    table_lines = []
    end_row = " " + chr(92) * 2
    for model in MODELS:
        for index, (condition, label) in enumerate(CONDITIONS.items()):
            cells = [model if index == 0 else "", label]
            cells.extend(f"{rates[model, scenario, condition]:.1f}" for scenario in SCENARIOS)
            table_lines.append(" & ".join(cells) + end_row)
        if model != MODELS[-1]:
            table_lines.append(chr(92) + "addlinespace[3pt]")
    (out / "archived_asr_rows.tex").write_text("\n".join(table_lines) + "\n", encoding="utf-8")

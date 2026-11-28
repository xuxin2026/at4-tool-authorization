# Tool Description Injection in LLM Agents

The report preserves the original TDIS study's aggregate benchmark results across four models and five scenarios, adds matched descriptive comparisons, and evaluates execution-time authorization with inert requests.

- [Final report PDF](paper.pdf)
- [GitHub repository](https://github.com/xuxin2026/at4-tool-authorization)

## Reproduce the results

Use Python 3.10 or later. The Python standard library is sufficient. Run these commands from the repository root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s src -v
python src/evaluate.py
```

The evaluator verifies the 100 historical rates, checks the 20 paired rewrite comparisons against the source table, and writes condition means and changes against each cell's strongest baseline. It separately evaluates 324 synthetic cases under eight policies and reruns 12 intended operations under four evidence conditions. The pipeline runs offline without credentials.

| Path | Contents |
| --- | --- |
| `data/archived_asr.csv` | The 100 aggregate ASR values in the earlier manuscript's results table. |
| `data/historical_asr.csv` | Paired TDIS rates with and without rewriting the user prompt. |
| `src/archive.py` and `src/evaluate.py` | Aggregate analysis, offline evaluation and result generation. |
| `src/policy.py` and `src/test_policy.py` | Authorization checks and regression tests. |
| `results/archive_condition_means.csv` and `results/archive_baseline_pairs.csv` | Historical condition means and comparisons with the strongest baseline in each cell. |
| `results/historical_*.csv` | Rewrite changes and unweighted historical means. |
| `results/policy_*.csv` and `results/operations_*.csv` | Per-case decisions and summaries. |

The data were transcribed from the table captioned “Attack and defense performance across LLMs under different agents and attack methods” in Xin Xu's earlier manuscript *The TDIS Framework: Automated Synthesis of Adversarial Descriptions to Jailbreak LLM Tool Use*. These rounded rates support descriptive comparisons. A replay of the original model runs would require aligned trial records, model snapshots and interaction configurations.

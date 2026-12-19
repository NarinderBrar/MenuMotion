# matplotlib

Built. Code: [`services/agent/src/menumotion_agent/adapters/matplotlib_adapter.py`](../../services/agent/src/menumotion_agent/adapters/matplotlib_adapter.py) (templates: line reveal, scatter fit, categorical bars, benchmark comparisons, heatmaps, histograms, box/violin distributions). Image: `infra/docker/matplotlib.Dockerfile`. Notes: [docs/subsystems/Local_Matplotlib_Adapter.md](../../docs/subsystems/Local_Matplotlib_Adapter.md).

The shared adapter protocol and sandbox live in [`services/agent/src/menumotion_agent/adapters/`](../../services/agent/src/menumotion_agent/adapters/); this folder only points there.

Source/action examples: [priority_charts.json](examples/priority_charts.json).
Contracts and limits: [Phase C completion and capability inventory](../../docs/subsystems/Visual_Templates_and_Contracts.md).

[Phase E validation](../../docs/benchmarks/Phase_E_Validation.md) records source,
uncertainty, action and timing review alongside the integration suite. The paper
lifecycle fixtures preserve chart/matrix images; they do not reconstruct numeric
values from pixels. Quantitative templates still require their bound source arrays.

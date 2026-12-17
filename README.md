# Project Horizon - AI Genius S7E3 demo repository

Start with the [standalone demo guide](DEMO-GUIDE.md). This is a synthetic project tracker with three checkpoints: evidence-based planning, read-only orchestration, and human-approved execution. The offline demo and test suite run on Python 3.12+ without installing packages or setting up Azure.

```powershell
python -B -m unittest discover -s tests -v
```

The workspace contains the entire starter repo. To put a copy under version control, copy the source files to an empty private repository and exclude `.venv`, `state`, and secrets. No Azure resources or GitHub repository are created by the demo.

"""Downloads rendered exclusively from frozen results; never refit or write a project."""

import base64
import hashlib
import io
import json
import re
import zipfile
from copy import deepcopy
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from projects import new_analysis
from reports import build_report, report_sections


def normalized_run(run):
    saved = deepcopy(run)
    kind = saved.get("workspace", "life")
    template = new_analysis("", workspace=kind)
    saved["settings"] = {**template["settings"], **saved["settings"]}
    saved["view"] = {**template["view"], **saved.get("view", {})}
    fits = saved["result"].get("fits", {})
    if fits and saved["view"].get("selected") not in fits:
        saved["view"]["selected"] = next(iter(fits))
    saved.setdefault("dataset_name", "")
    saved.setdefault("notes", "")
    saved.setdefault(
        "data_hash",
        hashlib.sha256(json.dumps(saved.get("data", []), sort_keys=True).encode()).hexdigest(),
    )
    return saved


def tables(value, path=""):
    if isinstance(value, dict):
        if isinstance(value.get("columns"), list) and isinstance(value.get("data"), list):
            yield path, pd.DataFrame(value["data"], columns=value["columns"])
        else:
            for key, child in value.items():
                if key not in {"build_provenance", "payload", "tree", "source"}:
                    yield from tables(child, f"{path}/{key}".strip("/"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from tables(child, f"{path}/{index + 1}")


def artifact(request) -> dict[str, Any]:
    runs = [normalized_run(run) for run in request["runs"]]
    if not runs or len(runs) > 100:
        raise ValueError("Choose 1–100 saved results.")
    format_name = request.get("format", "zip")
    if format_name == "sections":
        return {
            "sections": {run["id"]: [name for name, _ in report_sections(run)[2]] for run in runs}
        }
    if format_name not in {"zip", "html", "pdf"}:
        raise ValueError("Choose ZIP, HTML or PDF.")
    html, pdf = build_report(
        request.get("project_name", "Reliability Workstation"),
        runs,
        title=request.get("title", "Reliability report"),
        notes=request.get("notes", ""),
        include_data=request.get("include_data", False),
        executive=request.get("executive"),
        section_options=request.get("section_options"),
        context=request.get("context"),
    )
    mime = {"pdf": "application/pdf", "html": "text/html", "zip": "application/zip"}[format_name]
    if format_name == "zip":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("report.html", html)
            bundle.writestr("report.pdf", pdf)
            for run in runs:
                prefix = run["id"] + "/" if len(runs) > 1 else ""
                bundle.writestr(
                    prefix + "scenario.json", json.dumps(run, indent=2, allow_nan=False)
                )
                for path, frame in tables(run["result"]):
                    name = re.sub(r"[^a-zA-Z0-9_/-]", "_", path)
                    bundle.writestr(prefix + "tables/" + name + ".csv", frame.to_csv(index=False))
                plots = run.get("plot", {})
                views = plots.get("views") or {"chart": plots}
                for name, plot in views.items():
                    if plot.get("data"):
                        filename = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
                        figure = go.Figure(data=plot["data"], layout=plot["layout"])
                        bundle.writestr(
                            prefix + filename + ".html", figure.to_html(include_plotlyjs=True)
                        )
                bundle.writestr(prefix + "README.txt", "\n".join(run.get("assumptions", [])))
        content = buffer.getvalue()
    else:
        content = pdf if format_name == "pdf" else html
    return {
        "mime": mime,
        "filename": "reliability-report." + format_name,
        "content": base64.b64encode(content).decode(),
    }

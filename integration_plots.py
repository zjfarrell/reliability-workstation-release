"""Render imported frozen snapshots without refitting or changing stored inputs."""

import inspect
import json
from importlib import import_module

import pandas as pd

from integration_artifacts import normalized_run
from snapshots import unpack


def saved_plot(run):
    run = normalized_run(run)
    result, s, view = unpack(run["result"]), run["settings"], run["view"]
    kind = run["workspace"]
    if kind == "life":
        from life_plots import life_chart

        options = {
            k: v
            for k, v in view.items()
            if k in inspect.signature(life_chart).parameters
            and k not in {"selected", "mission", "unit"}
        }
        figure = life_chart(
            result,
            view["selected"],
            pd.DataFrame(run["data"]),
            view["mission"],
            s["unit"],
            **options,
        )
    elif kind == "alt":
        from alt_plots import alt_chart

        figure = alt_chart(result, view["selected"], pd.DataFrame(run["data"]), s, view)
    elif kind in {"system", "system_comparison"}:
        module = import_module("system_reliability" if kind == "system" else kind)
        figure = module.chart(result, view["plot_view"], view.get("show_ci", True))
    elif kind == "planning":
        from duration_planning import duration_chart
        from mean_planning import mean_chart
        from planning import plan_chart
        from sequential_planning import sequential_chart

        figure = {
            "duration": duration_chart,
            "mean_life": mean_chart,
            "sequential": sequential_chart,
        }.get(run["result"].get("kind"), plan_chart)(result)
    elif kind == "explorer":
        import explorer

        plots = {
            name: json.loads(explorer.chart(result, s["unit"], name).to_json())
            for name in explorer.PLOTS
        }
        return {"plot": {**plots["Survival"], "views": plots}}
    elif kind == "mission":
        from mission_workspace import chart, profile_chart

        figure = (
            profile_chart(result)
            if view.get("plot_view") == "Profile"
            else chart(result, view.get("show_ci", True))
        )
    else:
        module = import_module(
            {
                "physics": "fatigue",
                "physics_strain": "strain_life",
                "physics_crack": "crack_growth",
                "physics_mechanism": "mechanism_models",
                "mission": "mission_workspace",
            }.get(kind, kind)
        )
        parameters = inspect.signature(module.chart).parameters
        options = (
            view.copy()
            if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values())
            else {k: v for k, v in view.items() if k in parameters}
        )
        if "unit" in inspect.signature(module.chart).parameters:
            options["unit"] = s["unit"]
        figure = module.chart(result, **options)
    return {"plot": json.loads(figure.to_json())}

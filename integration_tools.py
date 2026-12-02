"""Native web tool definitions and adapters to the Workstation calculation engines."""

from copy import deepcopy
from importlib import import_module

UNITS = ["hours", "days", "months", "years", "cycles"]


def field(key, label, options=None, columns=None):
    return {
        "key": key,
        "label": label,
        **({"options": options} if options else {}),
        **({"columns": columns} if columns else {}),
    }


def definitions():
    """Explicitly expose supported controls; never infer an editable API from module globals."""
    f = field
    unit = f("unit", "Exposure unit", UNITS)
    confidence = f("confidence", "Confidence (%)")
    mission = f("mission", "Mission duration")
    return [
        {
            "id": "system",
            "name": "System reliability",
            "group": "Systems",
            "owner": "system",
            "module": "system_reliability",
            "tree": True,
            "fields": [unit, confidence, mission, f("horizon", "Plot horizon")],
        },
        {
            "id": "system_allocation",
            "name": "Reliability allocation",
            "group": "Systems",
            "owner": "system",
            "module": "system_allocation",
            "defaults": "DEFAULTS",
            "tree": True,
            "fields": [
                unit,
                confidence,
                mission,
                f("target", "Target reliability (%)"),
                f("conditions", "Operating conditions"),
                f("criterion", "Success criterion"),
            ],
            "note": "Equal allocation across installed Part requirements. Targets are requirements, not demonstrated reliability.",
        },
        {
            "id": "system_comparison",
            "name": "Design comparison",
            "group": "Systems",
            "owner": "system",
            "module": "system_comparison",
            "defaults": None,
            "comparison": True,
            "values": {"unit": "hours", "confidence": 95, "mission": 1000.0, "horizon": 3000.0},
            "fields": [unit, confidence, mission, f("horizon", "Plot horizon")],
        },
        {
            "id": "planning",
            "name": "Test planning",
            "group": "Testing",
            "owner": "part",
            "module": "planning",
            "defaults": "PLAN_SETTINGS",
            "fields": [
                f("mode", "Mode", ["Plan a test", "Evaluate a test"]),
                unit,
                f("reliability", "Target reliability (%)"),
                confidence,
                mission,
                f("allowed_failures", "Allowed failures"),
                f("sample_size", "Units tested"),
                f("observed_failures", "Observed failures"),
                f("conditions", "Test conditions"),
                f("criterion", "Pass criterion"),
            ],
            "note": "Exact binomial demonstration: each independent unit completes one specified mission.",
        },
        {
            "id": "alt",
            "name": "Accelerated life",
            "group": "Testing",
            "owner": "part",
            "module": "alt",
            "defaults": "ALT_SETTINGS",
            "rows": "alt_example",
            "fields": [
                unit,
                confidence,
                f(
                    "model",
                    "Model",
                    [
                        "Weibull / Exponential",
                        "Lognormal / Exponential",
                        "Exponential / Exponential",
                    ],
                ),
                f(
                    "rows",
                    "Temperature observations (°C)",
                    columns=["Time", "Status", "Stress", "Count"],
                ),
            ],
            "values": {"model": "Weibull / Exponential"},
            "note": "Single temperature stress; exponential acceleration relationship.",
        },
        {
            "id": "repairable",
            "name": "Repairable systems",
            "group": "Field & maintenance",
            "owner": "system",
            "module": "repairable",
            "rows": "example",
            "fields": [
                unit,
                confidence,
                f("rows", "Cumulative operating history", columns=["System", "Time", "Status"]),
            ],
            "note": "Each system needs an End row. Times are operating ages, not gaps between failures.",
        },
        {
            "id": "maintenance",
            "name": "Maintenance",
            "group": "Field & maintenance",
            "owner": "part",
            "module": "maintenance",
            "source": "weibull",
            "fields": [
                unit,
                f("currency", "Currency"),
                f("alpha", "Weibull scale α"),
                f("beta", "Weibull shape β"),
                f("preventive_cost", "Preventive replacement cost"),
                f("corrective_cost", "Corrective replacement cost"),
                f("current_interval", "Current replacement interval"),
            ],
            "note": "Age replacement with perfect restoration; use specified parameters or a pinned Weibull fit.",
        },
        {
            "id": "mission",
            "name": "Mission profiles",
            "group": "Field & maintenance",
            "owner": "part",
            "module": "mission_workspace",
            "source": "life",
            "required_source": True,
            "fields": [
                unit,
                confidence,
                f("repetitions", "Profile repetitions"),
                f("blocks", "Operating blocks", columns=["Block", "Duration", "Duty"]),
            ],
            "values": {
                "blocks": [
                    {"Block": "Operating", "Duration": 100.0, "Duty": 1.0},
                    {"Block": "Idle", "Duration": 20.0, "Duty": 0.0},
                ]
            },
            "note": "Pinned Life Data model; duty is the operating fraction from 0 to 1. Environmental acceleration is not applied.",
        },
        {
            "id": "explorer",
            "name": "Distribution explorer",
            "group": "Models",
            "owner": "part",
            "module": "explorer",
            "fields": [
                unit,
                f("scale", "Weibull scale α"),
                f("shape", "Weibull shape β"),
                f("target", "Mission duration"),
                f("age", "Survived age"),
                f("life_percentiles", "Life percentiles (%)"),
                f("sample_size", "Synthetic sample size"),
                f("seed", "Random seed"),
            ],
            "values": {"scale": 1000.0, "shape": 2.0},
            "note": "Fixed Weibull parameters. Generated observations are synthetic.",
        },
        {
            "id": "stress_strength",
            "name": "Stress–strength",
            "group": "Physics",
            "owner": "part",
            "module": "stress_strength",
            "fields": [
                f("unit", "Stress unit"),
                f("stress_mean", "Mean stress"),
                f("stress_sd", "Stress standard deviation"),
                f("strength_mean", "Mean strength"),
                f("strength_sd", "Strength standard deviation"),
            ],
            "values": {
                "stress_mean": 50.0,
                "stress_sd": 8.0,
                "strength_mean": 80.0,
                "strength_sd": 10.0,
            },
            "note": "Independent Normal stress and strength; probability applies to one load–capacity pairing.",
        },
        {
            "id": "physics",
            "name": "Stress–life fatigue",
            "group": "Physics",
            "owner": "part",
            "module": "fatigue",
            "fields": [
                f("unit", "Stress unit"),
                confidence,
                f("query_stress", "Query stress amplitude"),
                f("query_cycles", "Query cycles"),
                f("stress_ratio", "Stress ratio R"),
                f("a_rows", "Material tests", columns=["Stress", "Cycles", "Status"]),
                f("spectrum", "Load spectrum", columns=["Stress", "Cycles"]),
            ],
            "note": "Basquin test-data fit and Miner damage. Default material data are illustrative.",
        },
        {
            "id": "physics_strain",
            "name": "Strain–life fatigue",
            "group": "Physics",
            "owner": "part",
            "module": "strain_life",
            "fields": [
                f(
                    "correction",
                    "Mean-stress correction",
                    ["None", "Morrow", "Modified Morrow", "SWT"],
                ),
                f("strain_percent", "Strain amplitude (%)"),
                f("strain_mean_stress", "Mean stress (MPa)"),
            ],
            "parameters": True,
        },
        {
            "id": "physics_crack",
            "name": "Crack growth",
            "group": "Physics",
            "owner": "part",
            "module": "crack_growth",
            "fields": [
                f("endpoint", "Endpoint", ["Fracture", "Target crack size"]),
                f("a_geometry", "Crack geometry", ["Edge", "Centre"]),
            ],
            "parameters": True,
        },
        {
            "id": "physics_mechanism",
            "name": "Acceleration models",
            "group": "Physics",
            "owner": "part",
            "module": "mechanism_models",
            "fields": [
                unit,
                f("a_use_temp", "Use temperature (°C)"),
                f("a_test_temp", "Test temperature (°C)"),
                f("a_ea_arrhenius", "Activation energy (eV)"),
                f("test_exposure", "Test exposure"),
                f("target_exposure", "Target use exposure"),
            ],
            "note": "Arrhenius, constant temperature. Exposure equivalence does not demonstrate survival.",
        },
    ]


def tool_catalog():
    result = []
    for definition in definitions():
        d = deepcopy(definition)
        module = import_module(d["module"])
        defaults = (
            deepcopy(getattr(module, d.get("defaults", "SETTINGS"), {}))
            if d.get("defaults", "SETTINGS")
            else {}
        )
        defaults.update(d.get("values", {}))
        if d.get("parameters"):
            d["fields"] += [field("a_" + key, label) for key, label in module.PARAMETERS.items()]
        if d.get("rows"):
            defaults["rows"] = getattr(module, d["rows"])().to_dict("records")
        if d["id"] == "system":
            defaults.update({"mission": 1000.0, "horizon": 3000.0})
        d["values"] = {f["key"]: defaults[f["key"]] for f in d["fields"]}
        if d["id"] == "explorer":
            from integration_explorer import configuration

            d["explorer"] = configuration()
            d["values"] = d["explorer"]["values"]
            d["note"] = (
                "Fixed-parameter distributions; curves exclude fitted-parameter uncertainty."
            )
        if d["id"] == "planning":
            from integration_planning import configuration as planning_configuration

            d["planning"] = planning_configuration()
            d["values"] = d["planning"]["values"]
            d["note"] = ""
        if d["id"] == "maintenance":
            from integration_maintenance import configuration as maintenance_configuration

            d["maintenance"] = maintenance_configuration()
            d["values"] = d["maintenance"]["values"]
            d["note"] = ""
        if d["id"] == "stress_strength":
            from integration_stress_strength import configuration as interference_configuration

            d["stress_strength"] = interference_configuration()
            d["values"] = d["stress_strength"]["values"]
            d["note"] = ""
        if d["id"] == "repairable":
            from integration_repairable import configuration as repairable_configuration

            d["repairable"] = repairable_configuration()
            d["values"] = d["repairable"]["values"]
            d["note"] = ""
        if d["id"] == "alt":
            from integration_alt import configuration as alt_configuration

            d["alt"] = alt_configuration()
            d["values"] = d["alt"]["values"]
            d["fit_keys"] = d["alt"]["fit_keys"] + ["model"]
            d["note"] = ""
        if d["id"] in {"physics", "physics_strain", "physics_crack"}:
            from integration_physics import configuration as physics_configuration

            d["physics"] = physics_configuration(d["id"])
            d["values"] = d["physics"]["values"]
            d["note"] = ""
            d["preview"] = True
        if d["id"] == "physics_mechanism":
            from integration_mechanism import configuration as mechanism_configuration

            d["mechanism"] = mechanism_configuration()
            d["values"] = d["mechanism"]["values"]
            d["fit_keys"] = d["mechanism"]["fit_keys"]
            d["note"] = ""
            d["preview"] = True
        if d["id"] in {"system", "system_allocation", "system_comparison"}:
            from integration_systems import configuration as systems_configuration

            d["systems"] = systems_configuration(d["id"])
            d["values"] = d["systems"]["values"]
            d["note"] = ""
            d["preview"] = True
        if d["id"] == "mission":
            from integration_mission import configuration as mission_configuration

            d["mission"] = mission_configuration()
            d["values"] = d["mission"]["values"]
            d["note"] = ""
            d["preview"] = True
        if d["id"] in {
            "explorer",
            "planning",
            "maintenance",
            "stress_strength",
            "repairable",
            "alt",
        }:
            d["preview"] = True
        result.append(
            {k: v for k, v in d.items() if k not in {"module", "defaults", "parameters", "rows"}}
        )
    return result


def snapshot_view(kind, settings):
    spec = next(d for d in definitions() if d["id"] == kind)
    module = import_module(spec["module"])
    if kind == "system_comparison":
        return {
            "selected": "System design comparison",
            "plot_view": settings.get("plot_view", "Survival"),
            "show_ci": settings.get("show_ci", True),
        }
    if kind == "alt":
        defaults = module.DUAL_VIEW if settings.get("dual") else module.ALT_VIEW
        return {key: settings.get(key, value) for key, value in defaults.items()}
    view = deepcopy(
        getattr(module, "VIEW", getattr(module, "PLAN_VIEW", getattr(module, "ALT_VIEW", {})))
    )
    view.update({key: settings[key] for key in view if key in settings})
    if settings.get("models") and view.get("selected") not in settings["models"] and kind == "alt":
        view["selected"] = settings["models"][0]
    return view


def resolved_tree(tree, sources, parts, systems=(), owner_id=None, latest=None, profiles=()):
    """Replace browser references with authoritative saved models and Part identities.

    A subsystem block either inserts its pinned saved design (a group whose node IDs
    are prefixed with the block ID) or becomes a leaf using a fit owned by that System.
    Pinned designs are already resolved, so they need no live Part records. `latest` maps
    block IDs to the newest saved source at calculation time, recorded when newer than the pin.
    """
    from mission_workspace import source_from_run

    count = 0

    def visit(node, depth=0):
        nonlocal count
        count += 1
        if count > 80 or depth > 8 or not isinstance(node, dict):
            raise ValueError("System model exceeds 80 nodes or 8 levels.")
        if node.get("kind") == "subsystem":
            return subsystem(
                node, sources, systems, source_from_run, (latest or {}).get(node.get("id"))
            )
        if node.get("kind") == "part":
            part = next((p for p in parts if p["id"] == node.get("part_id")), None)
            if not part:
                raise ValueError("Choose a Part in this project.")
            ref = node.get("reference")
            source = None
            if ref:
                run = sources.get(ref.get("run_id"))
                if (
                    not run
                    or run["owner"]["id"] != part["id"]
                    or run.get("workspace", "life") not in {"life", "alt"}
                ):
                    raise ValueError("The saved model must belong to the installed Part.")
                source = source_from_run(run, ref.get("model"))
            from system_mission import resolved_profiles, resolved_state_models
            from system_standby import deployment

            name = str(node.get("name") or part["name"])
            models = resolved_state_models(
                {**node, "name": name}, part["id"], sources, source_from_run
            )
            changes = resolved_profiles({**node, "name": name}, profiles)
            return {
                "id": node["id"],
                "kind": "part",
                "name": name,
                "part_id": part["id"],
                "part_name": part["name"],
                "part_revision": part.get("revision", ""),
                "source": source,
                **({"state_models": models} if models else {}),
                **({"profiles": changes} if changes else {}),
                **(
                    {"deployment": deployment({**node, "name": name})}
                    if node.get("deployment") is not None
                    else {}
                ),
            }
        modes = None
        if depth == 0 and node.get("modes"):
            from system_mission import validate_modes

            # Named modes let a parent mission choose this design's states when it is a subsystem.
            modes = validate_modes(node["modes"], str(node.get("name") or "Modes"))
        return {
            "id": node["id"],
            "kind": node.get("kind"),
            "name": node.get("name", "Group"),
            "k": node.get("k", 1),
            "children": [visit(n, depth + 1) for n in node.get("children", [])],
            **({"switch": deepcopy(node.get("switch"))} if node.get("kind") == "standby" else {}),
            # Kept only so that calculation reports coupled combinations as unsupported.
            **(
                {"operating_states": deepcopy(node["operating_states"])}
                if "operating_states" in node
                else {}
            ),
            **({"modes": modes} if modes else {}),
        }

    resolved = visit(tree)
    owner = next((s for s in systems if s.get("id") == owner_id), {})
    check_containment(resolved, owner_id, owner.get("name", "This System"))
    return resolved


def subsystem(node, sources, systems, source_from_run, newest=None):
    """Resolve one subsystem block against its System and pinned saved result."""
    system = next((s for s in systems if s.get("id") == node.get("system_id")), None)
    if not system:
        raise ValueError("Choose a System in this project for every subsystem block.")
    name = str(node.get("name") or system["name"])
    if node.get("project_id"):
        raise ValueError(
            name + ": subsystems from other projects need the shared library, not yet available."
        )
    kind = node.get("source", "design")
    if kind not in {"design", "model"}:
        raise ValueError(name + ": choose a saved design or a system-level model.")
    meta = {
        "system_id": system["id"],
        "system_name": system["name"],
        "system_number": system.get("number", ""),
        "system_revision": system.get("revision", ""),
        "source": kind,
    }
    ref = node.get("reference")
    if not ref:
        # Allowed while designing; prediction reports the missing model.
        return {
            "id": node["id"],
            "kind": "part",
            "name": name,
            "part_name": system["name"],
            "part_revision": system.get("revision", ""),
            "source": None,
            "subsystem": meta,
        }
    run = sources.get(ref.get("run_id"))
    owned = run and run["owner"].get("kind") == "system" and run["owner"]["id"] == system["id"]
    meta.update(
        run_id=ref.get("run_id"),
        analysis_id=run and run.get("analysis_id"),
        analysis_name=run and run.get("analysis_name"),
        created_at=run and run.get("created_at"),
    )
    if isinstance(newest, dict) and newest.get("run_id") not in {None, ref.get("run_id")}:
        meta["newer"] = {
            key: str(newest.get(key) or "")[:200]
            for key in ("run_id", "created_at", "analysis_name")
        }
    if kind == "model":
        if not owned or run.get("workspace", "life") not in {"life", "alt"}:
            raise ValueError(
                name
                + ": the system-level model must be a Life Data or ALT fit of "
                + system["name"]
                + "."
            )
        meta["model"] = ref.get("model")
        from system_mission import resolved_state_models

        # A black-box subsystem degrades as one unit, with the System's own state models.
        models = resolved_state_models(
            {**node, "name": name}, system["id"], sources, source_from_run
        )
        return {
            "id": node["id"],
            "kind": "part",
            "name": name,
            "part_name": system["name"],
            "part_revision": system.get("revision", ""),
            "source": source_from_run(run, ref.get("model")),
            "subsystem": meta,
            **({"state_models": models} if models else {}),
        }
    if not owned or run.get("workspace") != "system":
        raise ValueError(
            name
            + ": the pinned design must be a saved System Reliability result of "
            + system["name"]
            + "."
        )
    design = deepcopy(run["settings"]["tree"])
    ids = {}
    for inner in walk_nodes(design):
        ids[inner["id"]] = node["id"] if inner is design else node["id"] + "/" + inner["id"]
    for inner in walk_nodes(design):
        inner["id"] = ids[inner["id"]]
        for mode in inner.get("modes", []):
            # Mode identities stay as saved: a parent's phases select them by ID.
            for key in ("states", "requirements", "modes"):
                mode[key] = {ids[k]: v for k, v in mode.get(key, {}).items() if k in ids}
    design.update(name=name, subsystem=meta)
    return design


def walk_nodes(node):
    yield node
    for child in node.get("children", []):
        yield from walk_nodes(child)


def check_containment(tree, owner_id, owner_name="This System"):
    """No System may contain itself, directly or through other Systems."""

    def visit(node, chain):
        meta = node.get("subsystem")
        if meta:
            chain = [*chain, (meta["system_id"], meta["system_name"])]
            if meta["system_id"] in {system_id for system_id, _ in chain[:-1]}:
                raise ValueError(
                    "A System cannot contain itself: " + " › ".join(n for _, n in chain) + "."
                )
        for child in node.get("children", []):
            visit(child, chain)

    visit(tree, [(owner_id, owner_name)] if owner_id else [])


def evaluate(request):
    """Run one allowlisted engine with frozen inputs and server-resolved dependencies.

    Every tool in definitions() has its own evaluator; anything else is rejected.
    """
    kind = request["tool"]
    if kind in {"physics", "physics_strain", "physics_crack"}:
        from integration_physics import evaluate as evaluate_physics

        return evaluate_physics(request)
    if kind in {"system", "system_allocation", "system_comparison"}:
        from integration_systems import evaluate as evaluate_systems

        return evaluate_systems(request)
    if kind == "physics_mechanism":
        from integration_mechanism import evaluate as evaluate_mechanism

        return evaluate_mechanism(request)
    if kind == "mission":
        from integration_mission import evaluate as evaluate_mission

        return evaluate_mission(request)
    if kind == "alt":
        from integration_alt import evaluate as evaluate_alt

        return evaluate_alt(request)
    if kind == "repairable":
        from integration_repairable import evaluate as evaluate_repairable

        return evaluate_repairable(request)
    if kind == "stress_strength":
        from integration_stress_strength import evaluate as evaluate_interference

        return evaluate_interference(request)
    if kind == "maintenance":
        from integration_maintenance import evaluate as evaluate_maintenance

        return evaluate_maintenance(request)
    if kind == "planning":
        from integration_planning import evaluate as evaluate_planning

        return evaluate_planning(request)
    if kind == "explorer":
        from integration_explorer import evaluate as evaluate_explorer

        return evaluate_explorer(request)
    raise ValueError("Unsupported Workstation tool.")

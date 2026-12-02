"""Supported model definitions shared by fitting, snapshots, and plots.

Existing model keys remain stable so saved projects keep their meaning.
"""

from dataclasses import dataclass

from reliability import Distributions, Fitters


@dataclass(frozen=True)
class Model:
    family: str
    count: int
    color: str
    compound: str | None = None
    adjustment: str | None = None

    @property
    def fitter(self):
        if self.adjustment:
            return getattr(Fitters, f"Fit_Weibull_{self.adjustment}")
        if self.compound:
            return getattr(Fitters, f"Fit_Weibull_{self.compound}")
        return getattr(Fitters, f"Fit_{self.family}_{self.count}P")

    @property
    def distribution(self):
        return getattr(Distributions, self.family + "_Distribution")

    @property
    def shifted(self):
        return not self.adjustment and (
            self.count == 3 or (self.family == "Exponential" and self.count == 2)
        )

    @property
    def curve_ci(self):
        return self.family != "Beta" and not self.compound and not self.adjustment

    @property
    def parameters(self):
        if self.adjustment:
            return ["alpha", "beta", "DS", "ZI"]
        if self.compound:
            return ["alpha_1", "beta_1", "alpha_2", "beta_2"] + (
                ["proportion_1"] if self.compound == "Mixture" else []
            )
        if self.family == "Exponential":
            params = ["Lambda", "Lambda_SE"]
        elif self.family in {"Normal", "Gumbel", "Lognormal"}:
            params = ["mu", "sigma", "mu_SE", "sigma_SE", "Cov_mu_sigma"]
        elif self.family == "Beta":
            params = ["alpha", "beta"]
        else:
            params = ["alpha", "beta", "alpha_SE", "beta_SE", "Cov_alpha_beta"]
            if self.family == "Gamma":
                params += ["mu", "mu_SE", "Cov_mu_beta"]
        return params + (["gamma"] if self.shifted else [])


MODEL_SPECS = {
    "Weibull": Model("Weibull", 2, "#087f72"),
    "Lognormal": Model("Lognormal", 2, "#c8803d"),
    "Exponential": Model("Exponential", 1, "#7483b3"),
    "Gamma": Model("Gamma", 2, "#b77789"),
    "Normal": Model("Normal", 2, "#386cb0"),
    "Gumbel": Model("Gumbel", 2, "#79649d"),
    "Loglogistic": Model("Loglogistic", 2, "#8c7621"),
    "Beta": Model("Beta", 2, "#b14a46"),
    "Weibull 3P": Model("Weibull", 3, "#17634f"),
    "Lognormal 3P": Model("Lognormal", 3, "#a4531c"),
    "Exponential 2P": Model("Exponential", 2, "#434d87"),
    "Gamma 3P": Model("Gamma", 3, "#904563"),
    "Loglogistic 3P": Model("Loglogistic", 3, "#665416"),
    "Weibull mixture": Model("Weibull", 5, "#b05a26", "Mixture"),
    "Weibull competing risks": Model("Weibull", 4, "#5a5aa5", "CR"),
    "Weibull DS": Model("Weibull", 3, "#9c703a", adjustment="DS"),
    "Weibull ZI": Model("Weibull", 3, "#346f96", adjustment="ZI"),
    "Weibull DSZI": Model("Weibull", 4, "#995d88", adjustment="DSZI"),
}
STANDARD_MODELS = [
    name for name, spec in MODEL_SPECS.items() if not spec.compound and not spec.adjustment
]
MODELS = {name: spec.fitter for name, spec in MODEL_SPECS.items()}
DEFAULT_MODELS = ["Weibull", "Lognormal", "Exponential", "Gamma"]


def model_notes(name, distribution):
    spec = MODEL_SPECS[name]
    notes = []
    if spec.adjustment:
        notes.append(
            f"Failure at time zero: {distribution.ZI:.1%}. Eventual failure fraction: {distribution.DS:.1%}."
        )
        notes.append(
            "Not reached means the requested failure fraction has no finite life under this model. A non-failing fraction is a model assumption, not proof of unlimited life. Curve and life-quantile intervals are unavailable."
        )
        if distribution.ZI > 0:
            notes.append(
                "Density and hazard curves describe positive lifetimes; the probability mass at zero is separate."
            )
    if spec.shifted:
        notes.append("Curve and life-quantile intervals hold the fitted threshold fixed.")
    if name == "Exponential 2P":
        notes.append("A confidence interval for the threshold is unavailable.")
    if spec.family == "Beta":
        notes.append(
            "Beta uses the input scale (0–1); curve and life-quantile confidence intervals are unavailable."
        )
    if spec.compound:
        if spec.compound == "Mixture":
            notes.append(
                f"Two subpopulations: {distribution.proportion_1:.1%} / {1 - distribution.proportion_1:.1%}. Survival is their weighted average."
            )
        else:
            notes.append(
                "Two independent failure mechanisms per unit; the first failure ends life. Survival is the product of component survivals. Component CDFs are latent lifetimes, not cause-specific failure probabilities."
            )
        notes.append(
            "Combined-curve and life-quantile confidence intervals are unavailable. Fitted components do not identify physical failure causes."
        )
    if spec.family == "Gumbel":
        notes.append("Gumbel uses the minimum extreme-value convention.")
    if spec.family in {"Normal", "Gumbel"}:
        below_zero = float(distribution.CDF(xvals=0, show_plot=False))
        if below_zero >= 0.00005:
            notes.append(f"This model assigns {below_zero:.2%} probability to negative lifetimes.")
    return notes

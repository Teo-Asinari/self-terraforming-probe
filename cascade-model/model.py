"""
Self-terraforming probe: multi-stage reaction cascade model.

Models the probe as a system of coupled ODEs where environmental
conditions (temperature, pressure, regolith composition) determine
which reaction pathways dominate. Run under different "landing site"
parameter sets to demonstrate branching behavior quantitatively.

Requires: numpy, scipy, matplotlib
Install:  pip install numpy scipy matplotlib
"""

import numpy as np
from scipy.integrate import solve_ivp
import matplotlib.pyplot as plt
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Physical constants and unit conversions
# ---------------------------------------------------------------------------

R = 8.314  # J/(mol·K)

# ---------------------------------------------------------------------------
# Landing-site parameter sets
# ---------------------------------------------------------------------------

@dataclass
class LandingSite:
    """Environmental conditions at a landing site."""
    name: str
    T: float           # surface temperature (K)
    P_CO2: float       # CO₂ partial pressure (Pa)
    perchlorate: float  # regolith perchlorate mass fraction (0-1)
    ice_fraction: float # regolith water-ice mass fraction (0-1)
    iron_oxide: float   # regolith iron-oxide mass fraction (0-1)
    UV_flux: float      # UV flux at surface (W/m²)

SITES = {
    "high_perchlorate": LandingSite(
        name="Acidalia Planitia (high perchlorate)",
        T=220,            # K, ~-53°C
        P_CO2=600,        # Pa (~6 mbar)
        perchlorate=0.01, # 1% — elevated
        ice_fraction=0.02,
        iron_oxide=0.15,
        UV_flux=25,
    ),
    "ice_rich": LandingSite(
        name="Utopia Planitia (ice-rich)",
        T=200,            # K, ~-73°C — colder
        P_CO2=600,
        perchlorate=0.005,
        ice_fraction=0.15, # 15% ice by mass in top layer
        iron_oxide=0.10,
        UV_flux=20,
    ),
    "basaltic": LandingSite(
        name="Syrtis Major (basaltic)",
        T=240,            # K, ~-33°C — warmer equatorial
        P_CO2=600,
        perchlorate=0.003,
        ice_fraction=0.01,
        iron_oxide=0.25,  # iron-rich basalt
        UV_flux=30,
    ),
}

# ---------------------------------------------------------------------------
# Probe payload parameters
# ---------------------------------------------------------------------------

@dataclass
class Payload:
    """Physical parameters of the layered probe."""
    NaH_mass: float = 1.5        # kg of NaH (stage 1 fuel)
    Na_mass: float = 0.5         # kg metallic Na (perchlorate reducer)
    catalyst_mass: float = 0.3   # kg Ru/Ni/Fe nanoparticles (stage 2)
    photocatalyst_mass: float = 0.5  # kg TiO₂ (stage 3)
    outer_porosity: float = 0.3  # porosity of outer shell (0-1)
    mid_porosity: float = 0.2
    inner_porosity: float = 0.4  # higher porosity for UV penetration

# Molar masses (g/mol)
M_NaH = 24.0
M_Na = 23.0
M_CO2 = 44.0
M_H2 = 2.0
M_H2O = 18.0
M_O2 = 32.0
M_CH4 = 16.0
M_CO = 28.0
M_NaHCO3 = 84.0
M_perchlorate = 223.2  # Mg(ClO₄)₂

# ---------------------------------------------------------------------------
# State vector layout
# ---------------------------------------------------------------------------
# y[0]: NaH         (mol)  — stage 1 reactant
# y[1]: Na          (mol)  — stage 1 reactant (perchlorate pathway)
# y[2]: CO2_local   (mol)  — local CO₂ available
# y[3]: H2          (mol)  — intermediate product
# y[4]: H2O         (mol)  — intermediate / product
# y[5]: O2          (mol)  — product
# y[6]: CH4         (mol)  — product
# y[7]: CO          (mol)  — intermediate
# y[8]: catalyst_SA (m²)   — exposed catalytic surface area
# y[9]: photo_SA    (m²)   — exposed photocatalytic surface area
# y[10]: T_local    (K)    — local temperature (thermal model)

N_VARS = 11
LABELS = [
    "NaH", "Na", "CO₂ (local)", "H₂", "H₂O",
    "O₂", "CH₄", "CO", "Catalyst SA", "Photo SA", "T_local",
]

# ---------------------------------------------------------------------------
# Rate expressions
# ---------------------------------------------------------------------------

def arrhenius(A, Ea, T):
    """Arrhenius rate constant."""
    return A * np.exp(-Ea / (R * T))


def cascade_rhs(t, y, site: LandingSite, payload: Payload):
    """Right-hand side of the ODE system."""
    # Unpack state
    NaH, Na, CO2, H2, H2O, O2, CH4, CO, cat_SA, photo_SA, T_loc = y

    # Clamp negatives (numerical artifact protection)
    NaH = max(NaH, 0)
    Na = max(Na, 0)
    CO2 = max(CO2, 0)
    H2 = max(H2, 0)
    H2O = max(H2O, 0)
    O2 = max(O2, 0)
    CH4 = max(CH4, 0)
    CO = max(CO, 0)
    cat_SA = max(cat_SA, 0)
    photo_SA = max(photo_SA, 0)

    dydt = np.zeros(N_VARS)

    # --- Stage 1: Boot sequence ---

    # Reaction 1a: NaH + CO₂ → NaHCO₃  (ΔH ≈ -127 kJ/mol)
    # NaH is highly reactive — low activation energy, spontaneous at Mars T
    # Rate limited by CO₂ diffusion to the surface at low pressure
    k1a = arrhenius(0.02, 5e3, T_loc)
    r1a = k1a * NaH * (CO2 / (CO2 + 1.0))  # Michaelis-like CO₂ dependence
    dH1a = 127e3  # J/mol released

    # Reaction 1b: 8Na + Mg(ClO₄)₂ → 8NaCl + MgO + 4O₂  (ΔH ≈ -3460 kJ/mol)
    # Perchlorate available from regolith — modeled as reservoir, depends heavily on site
    perchlorate_avail = site.perchlorate * 200  # effective mol equivalent in contact zone
    k1b = arrhenius(0.05, 4e3, T_loc)
    r1b = k1b * Na * (perchlorate_avail / (perchlorate_avail + 0.1))
    dH1b = 3460e3 / 8  # per mol Na

    # Reaction 1c: NaH + H₂O → NaOH + H₂  (if ice present)
    # Requires ice to melt/sublime to be accessible — strong dependence on ice fraction and T
    ice_avail = site.ice_fraction * 200  # effective mol equivalent in contact zone
    k1c = arrhenius(0.03, 5e3, T_loc) * min(T_loc / 273.0, 1.0)  # rate drops at low T
    r1c = k1c * NaH * (ice_avail / (ice_avail + 0.5))
    dH1c = 80e3  # J/mol, moderately exothermic

    # NaH consumption
    dydt[0] = -(r1a + r1c)
    # Na consumption
    dydt[1] = -r1b
    # CO₂ consumption from stage 1
    dydt[2] = -r1a
    # H₂ production (from 1a: NaH liberates H; from 1c: direct)
    dydt[3] = r1a * 0.5 + r1c  # 1a yields ~0.5 mol H₂ equivalent; 1c yields 1
    # H₂O consumed by 1c (but only if water is available)
    dydt[4] = -r1c * min(H2O / (H2O + 0.01), 1.0)  # rate-limited by water availability
    # O₂ from perchlorate reduction: 4 mol O₂ per 8 mol Na
    dydt[5] = r1b * 0.5

    # --- Catalyst / photocatalyst exposure ---
    # As outer shell (NaH + Na) is consumed, inner layers are exposed.
    # Catalyst SA grows as a function of consumed outer material.
    initial_outer = (payload.NaH_mass / M_NaH * 1e3) + (payload.Na_mass / M_Na * 1e3)
    consumed_outer = max(initial_outer - NaH - Na, 0)
    exposure_frac = min(consumed_outer / max(initial_outer, 1e-6), 1.0)

    max_cat_SA = payload.catalyst_mass * 50  # m² per kg (nanoparticles)
    max_photo_SA = payload.photocatalyst_mass * 80  # m² per kg (nanostructured TiO₂)

    # Catalyst area ramps up as outer shell is consumed
    target_cat_SA = max_cat_SA * min(exposure_frac * 2, 1.0)
    dydt[8] = 0.1 * (target_cat_SA - cat_SA)  # relaxation dynamics

    # Photocatalyst only exposed after catalyst layer is substantially exposed
    photo_exposure = max(exposure_frac - 0.5, 0) * 2  # ramps from 0 to 1
    target_photo_SA = max_photo_SA * min(photo_exposure, 1.0)

    # Iron oxide from regolith contributes additional catalytic surface
    iron_cat_boost = site.iron_oxide * 5.0  # m², from regolith participation
    target_cat_SA += iron_cat_boost * exposure_frac

    dydt[9] = 0.05 * (target_photo_SA - photo_SA)

    # --- Stage 2: Catalytic reactions ---
    # Only active when catalyst surface area is appreciable

    # Sabatier: CO₂ + 4H₂ → CH₄ + 2H₂O  (ΔH = -165 kJ/mol)
    # Requires catalyst and elevated temperature — higher Ea than stage 1
    k_sab = arrhenius(0.01, 8e3, T_loc) * cat_SA
    r_sab = k_sab * CO2 * H2 / (1 + 0.5 * H2 + 0.5 * CO2)  # simplified L-H kinetics
    dH_sab = 165e3

    # Reverse water-gas shift: CO₂ + H₂ → CO + H₂O  (ΔH = +41 kJ/mol)
    k_rwgs = arrhenius(0.005, 7e3, T_loc) * cat_SA
    r_rwgs = k_rwgs * CO2 * H2 / (1 + 0.5 * H2 + 0.5 * CO2)
    dH_rwgs = -41e3  # endothermic (negative heat release)

    dydt[2] += -(r_sab + r_rwgs)      # CO₂ consumed
    dydt[3] += -(4 * r_sab + r_rwgs)  # H₂ consumed
    dydt[4] += 2 * r_sab + r_rwgs     # H₂O produced
    dydt[6] += r_sab                   # CH₄ produced
    dydt[7] += r_rwgs                  # CO produced

    # --- Stage 3: Photocatalytic regime ---
    # Driven by UV flux, only when photocatalyst is exposed

    # Photocatalytic CO₂ splitting: CO₂ → CO + ½O₂
    # Rate proportional to UV flux × photocatalyst area × CO₂ availability
    quantum_eff = 0.02  # 2% quantum efficiency (realistic for TiO₂)
    UV_energy_per_mol = 300e3  # ~300 kJ/mol for UV photons at ~400nm
    r_photo_CO2 = (site.UV_flux * photo_SA * quantum_eff / UV_energy_per_mol
                   * CO2 / (CO2 + 0.5))

    # Photocatalytic water splitting: H₂O → H₂ + ½O₂
    r_photo_H2O = (site.UV_flux * photo_SA * quantum_eff * 0.5 / UV_energy_per_mol
                   * H2O / (H2O + 0.5))

    dydt[2] += -r_photo_CO2
    dydt[3] += r_photo_H2O
    dydt[4] += -r_photo_H2O
    dydt[5] += 0.5 * r_photo_CO2 + 0.5 * r_photo_H2O
    dydt[7] += r_photo_CO2

    # --- CO₂ replenishment from atmosphere ---
    # Local CO₂ is replenished by diffusion from ambient atmosphere
    # At 600 Pa, ~6 mbar — Mars atmosphere is thin but CO₂ is always available
    CO2_ambient = site.P_CO2 / (R * site.T) * 0.5  # mol in local interaction volume (~0.5 m³)
    k_diff = 0.5  # fast diffusion (thin atmosphere, open surface)
    dydt[2] += k_diff * (CO2_ambient - CO2)  # relaxation to ambient

    # --- Thermal model ---
    # Simple lumped thermal model: heat generation vs radiation loss
    heat_gen = (r1a * dH1a + r1b * dH1b + r1c * dH1c
                + r_sab * dH_sab + r_rwgs * dH_rwgs)
    heat_capacity = 100000  # J/K, thermal mass: probe + surrounding regolith hemisphere (~100 kg at ~1 kJ/kg·K)
    radiative_loss = 5.67e-8 * 0.5 * (T_loc**4 - site.T**4)  # Stefan-Boltzmann, exposed surface
    conductive_loss = 5.0 * (T_loc - site.T)  # conduction into regolith (significant heat sink)
    gas_escape_loss = 50.0 * (H2 + O2) * max(T_loc - site.T, 0)  # hot gas carries heat away
    dydt[10] = (heat_gen - radiative_loss - conductive_loss - gas_escape_loss) / heat_capacity

    return dydt


# ---------------------------------------------------------------------------
# Initial conditions
# ---------------------------------------------------------------------------

def initial_state(payload: Payload, site: LandingSite) -> np.ndarray:
    """Build initial state vector from payload and site."""
    y0 = np.zeros(N_VARS)
    y0[0] = payload.NaH_mass / M_NaH * 1e3   # mol NaH
    y0[1] = payload.Na_mass / M_Na * 1e3      # mol Na
    y0[2] = site.P_CO2 / (R * site.T) * 0.1   # initial local CO₂ (mol)
    y0[3] = 0.0   # no H₂ initially
    y0[4] = site.ice_fraction * 500            # water from local ice (mol, ~1kg per 0.1 fraction)
    y0[5] = 0.0   # no O₂
    y0[6] = 0.0   # no CH₄
    y0[7] = 0.0   # no CO
    y0[8] = 0.0   # no catalyst exposed yet
    y0[9] = 0.0   # no photocatalyst exposed yet
    y0[10] = site.T  # start at ambient temperature
    return y0


# ---------------------------------------------------------------------------
# Simulation runner
# ---------------------------------------------------------------------------

def run_simulation(site: LandingSite, payload: Payload = None,
                   t_span=(0, 1000), n_points=2000):
    """Run the cascade simulation for a given landing site."""
    if payload is None:
        payload = Payload()

    y0 = initial_state(payload, site)
    t_eval = np.linspace(t_span[0], t_span[1], n_points)

    sol = solve_ivp(
        cascade_rhs, t_span, y0,
        args=(site, payload),
        method="LSODA",
        t_eval=t_eval,
        rtol=1e-8,
        atol=1e-10,
        max_step=1.0,
    )

    if not sol.success:
        print(f"Warning: solver did not converge for {site.name}: {sol.message}")

    return sol


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_single_site(sol, site: LandingSite, output_dir: Path):
    """Generate plots for a single landing site."""
    t = sol.t

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    fig.suptitle(f"Cascade Evolution — {site.name}", fontsize=14, fontweight="bold")

    # Panel 1: Stage 1 reactants
    ax = axes[0, 0]
    ax.plot(t, sol.y[0], label="NaH", linewidth=2)
    ax.plot(t, sol.y[1], label="Na", linewidth=2)
    ax.set_xlabel("Time (hours)")
    ax.set_ylabel("Amount (mol)")
    ax.set_title("Stage 1: Reactant Consumption")
    ax.legend()
    ax.grid(True, alpha=0.3)

    # Panel 2: Key products
    ax = axes[0, 1]
    ax.plot(t, sol.y[3], label="H₂", linewidth=2)
    ax.plot(t, sol.y[5], label="O₂", linewidth=2, color="green")
    ax.plot(t, sol.y[6], label="CH₄", linewidth=2, color="orange")
    ax.plot(t, sol.y[7], label="CO", linewidth=2, color="brown")
    ax.set_xlabel("Time (hours)")
    ax.set_ylabel("Amount (mol)")
    ax.set_title("Products: Atmospheric Species")
    ax.legend()
    ax.grid(True, alpha=0.3)

    # Panel 3: Catalytic surface areas
    ax = axes[1, 0]
    ax.plot(t, sol.y[8], label="Catalyst SA", linewidth=2, color="purple")
    ax.plot(t, sol.y[9], label="Photocatalyst SA", linewidth=2, color="red")
    ax.set_xlabel("Time (hours)")
    ax.set_ylabel("Surface area (m²)")
    ax.set_title("Catalytic Surface Exposure")
    ax.legend()
    ax.grid(True, alpha=0.3)

    # Panel 4: Local temperature
    ax = axes[1, 1]
    ax.plot(t, sol.y[10], label="T_local", linewidth=2, color="red")
    ax.axhline(y=site.T, color="blue", linestyle="--", alpha=0.5, label="T_ambient")
    ax.set_xlabel("Time (hours)")
    ax.set_ylabel("Temperature (K)")
    ax.set_title("Thermal Evolution")
    ax.legend()
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    fname = output_dir / f"cascade_{site.name.split('(')[0].strip().replace(' ', '_').lower()}.png"
    plt.savefig(fname, dpi=150)
    plt.close()
    print(f"  Saved: {fname}")


def plot_comparison(solutions: dict, output_dir: Path):
    """Compare key outputs across all landing sites."""
    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    fig.suptitle("Branching Behavior: Same Payload, Different Environments",
                 fontsize=14, fontweight="bold")

    colors = {"high_perchlorate": "#e74c3c", "ice_rich": "#3498db", "basaltic": "#2ecc71"}

    for key, (sol, site) in solutions.items():
        c = colors.get(key, "black")
        label = site.name.split("(")[1].rstrip(")")

        # O₂ production
        axes[0, 0].plot(sol.t, sol.y[5], label=label, color=c, linewidth=2)
        # H₂ evolution
        axes[0, 1].plot(sol.t, sol.y[3], label=label, color=c, linewidth=2)
        # CH₄ production
        axes[1, 0].plot(sol.t, sol.y[6], label=label, color=c, linewidth=2)
        # Temperature
        axes[1, 1].plot(sol.t, sol.y[10], label=label, color=c, linewidth=2)

    for ax, title, ylabel in [
        (axes[0, 0], "O₂ Production", "O₂ (mol)"),
        (axes[0, 1], "H₂ Evolution", "H₂ (mol)"),
        (axes[1, 0], "CH₄ Production", "CH₄ (mol)"),
        (axes[1, 1], "Thermal Profile", "Temperature (K)"),
    ]:
        ax.set_title(title)
        ax.set_xlabel("Time (hours)")
        ax.set_ylabel(ylabel)
        ax.legend()
        ax.grid(True, alpha=0.3)

    plt.tight_layout()
    fname = output_dir / "cascade_comparison.png"
    plt.savefig(fname, dpi=150)
    plt.close()
    print(f"  Saved: {fname}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    output_dir = Path(__file__).parent / "plots"
    output_dir.mkdir(exist_ok=True)

    payload = Payload()
    solutions = {}

    print("Self-Terraforming Probe — Cascade Model")
    print("=" * 50)

    for key, site in SITES.items():
        print(f"\nSimulating: {site.name}")
        print(f"  T={site.T}K, P_CO₂={site.P_CO2}Pa, "
              f"perchlorate={site.perchlorate*100:.1f}%, "
              f"ice={site.ice_fraction*100:.1f}%, "
              f"iron_oxide={site.iron_oxide*100:.1f}%")

        sol = run_simulation(site, payload)
        solutions[key] = (sol, site)

        print(f"  Final state (t={sol.t[-1]:.0f}h):")
        print(f"    NaH remaining: {sol.y[0, -1]:.2f} mol")
        print(f"    Na remaining:  {sol.y[1, -1]:.2f} mol")
        print(f"    H₂ produced:   {sol.y[3, -1]:.2f} mol")
        print(f"    O₂ produced:   {sol.y[5, -1]:.2f} mol")
        print(f"    CH₄ produced:  {sol.y[6, -1]:.2f} mol")
        print(f"    CO produced:   {sol.y[7, -1]:.2f} mol")
        print(f"    Catalyst SA:   {sol.y[8, -1]:.2f} m²")
        print(f"    Photo SA:      {sol.y[9, -1]:.2f} m²")
        print(f"    CO₂ local:     {sol.y[2, -1]:.4f} mol")
        print(f"    H₂O local:     {sol.y[4, -1]:.2f} mol")
        print(f"    T_local:       {sol.y[10, -1]:.1f} K")

        plot_single_site(sol, site, output_dir)

    print("\nGenerating comparison plot...")
    plot_comparison(solutions, output_dir)

    print("\nDone. Plots saved to:", output_dir)


if __name__ == "__main__":
    main()

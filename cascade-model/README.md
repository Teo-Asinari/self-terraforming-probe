# Cascade Model

A coupled ODE simulation of the multi-stage reaction cascade
described in the main design study. Models the probe as a
dynamical system where environmental conditions determine
which reaction pathways dominate.

## What it does

The model tracks 11 state variables over time:

| Variable | Description |
|----------|-------------|
| NaH | Stage 1 reactant (alkali metal hydride) |
| Na | Stage 1 reactant (perchlorate reducer) |
| CO₂ | Local CO₂ concentration |
| H₂ | Hydrogen (intermediate) |
| H₂O | Water (intermediate/product) |
| O₂ | Oxygen (product) |
| CH₄ | Methane (product) |
| CO | Carbon monoxide (intermediate) |
| Catalyst SA | Exposed catalytic surface area (stage 2) |
| Photo SA | Exposed photocatalytic surface area (stage 3) |
| T_local | Local temperature |

These are coupled through the three-stage cascade:

- **Stage 1** (boot): NaH + CO₂, Na + perchlorates, NaH + ice
- **Stage 2** (catalytic): Sabatier reaction, reverse water-gas shift
- **Stage 3** (photocatalytic): CO₂ splitting, water splitting under UV

The simulation runs the same payload composition under three
different landing-site conditions:

1. **Acidalia Planitia** — high perchlorate (1%), moderate ice
2. **Utopia Planitia** — ice-rich (15%), lower temperature
3. **Syrtis Major** — basaltic, iron-rich (25%), warmer

## Running it

```bash
pip install numpy scipy matplotlib
python model.py
```

This produces:
- Individual 4-panel plots for each landing site
- A comparison plot showing how the same payload follows
  different reaction pathways under different conditions

All plots are saved to `cascade-model/plots/`.

## What to look for

The key result is **branching behavior**: the same payload
composition produces quantitatively different outputs
depending on landing conditions.

- **High-perchlorate site:** Fast, energetic stage 1.
  High O₂ production from perchlorate decomposition.
  Temperature spike is largest. Alkali metals are consumed
  quickly — stage 2 onset is earliest.

- **Ice-rich site:** Stage 1 includes hydrolysis (NaH + H₂O).
  Higher H₂ production enables more Sabatier chemistry in
  stage 2 — more CH₄ output. Temperature rise is moderate.

- **Basaltic site:** Iron-oxide regolith contributes
  additional catalytic surface area, boosting stage 2
  efficiency. Warmer ambient temperature lowers activation
  barriers across all stages.

## Limitations

This is a qualitative demonstration model, not a
quantitative prediction tool:

- Rate constants (pre-exponential factors, activation
  energies) are order-of-magnitude estimates, not from
  experimental kinetics data
- The thermal model is heavily simplified (lumped
  capacitance, no spatial resolution)
- CO₂ replenishment from the atmosphere uses a simple
  diffusion approximation rather than full transport
- Catalyst degradation is not modeled
- No spatial dimension — this is a well-mixed reactor,
  not a spatially resolved system

The purpose is to show that the cascade *architecture*
produces branching behavior, not to predict exact
concentrations or timescales.

## Extending the model

Some directions for making this more quantitative:

- Replace estimated rate constants with values from
  literature (NIST kinetics database, experimental studies
  of NaH/CO₂ reactions)
- Add catalyst deactivation terms (sintering, poisoning)
- Introduce a 1D spatial model (radial from probe center)
- Couple to a simple atmospheric diffusion model for
  propagation effects
- Parameter sweeps over payload composition to find
  optimal formulations (connects to the payload
  optimization problem)

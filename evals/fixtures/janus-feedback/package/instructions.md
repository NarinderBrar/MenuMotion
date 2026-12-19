# Synthetic Janus feedback fixture — upload instructions

This entire project is synthetic, not peer reviewed, and intended for private/staging evaluation. No public MenuMotion release. Fictional names are placeholders. Treat this as a demonstration, not a real research submission.

## Video instructions

- Target video: 125 s, six scenes, English, 16:9, calm scientific narration.
- No recording or prewritten narration is supplied; draft narration from the manuscript.
- All scene timings are targets; no audio or measured captions are supplied.
- Use “Synthetic data”, “Model output — synthetic”, or “Illustration” visibly. Do not describe the speed rows as real recorded measurements.
- Preserve the qualifications: planar model, assumed parameters, no work extraction, no experimental validation.
- Manuscript: manuscript.pdf, 12 pages.

## Lab instructions

Build a data explorer using the supplied synthetic/model-output CSVs. Let viewers compare fuel levels, inspect free trajectories, and compare feedback conditions and delays. Use units from the dictionary below and preserve negative G values and all uncertainty intervals. A CSV alone does not define a reviewed simulator: do not invent a physics engine or present sliders as new simulations. Keep a synthetic/model-output label visible and disclose planar, assumed-model limits.

## Data dictionary

All CSVs are UTF-8, comma separated, with decimal points. Missing values: none. No actual instrument records. “Fuel” is an assigned variable, not an experimental preparation.

### data/speed_vs_fuel.csv — 180 rows

particle_id: unique synthetic particle ID. h2o2_wt_pct: assigned hydrogen peroxide weight percent, one of 0, 0.5, 1, 2, 5, 10. speed_um_per_s: artificial particle-level speed in μm/s, clipped Gaussian observations around 14c/(2+c). n_frames: assigned frame count, 1200, not independent replicates. temperature_C: assigned temperature, 25 °C. Noise SD = 0.25 + 0.05 times generating speed (μm/s). Zero-fuel clipping creates a positive observation bias.

### data/feedback_delay.csv — 27 rows

condition: heading_age, position_age or both_age. delay_tau_R: requested delay divided by 2.58 s, one of 0, .125, .25, .5, .75, 1, 1.5, 2, 3. G: dimensionless 1−R_feedback/R_yoked; may be negative. ci_low, ci_high: pointwise 95% paired percentile bootstrap interval (400 replicates). n_trials: 512 pairs (512 per arm, 1024 paths). seed: NumPy generator seed. effective_delay_s: requested delay rounded to the 0.02 s solver grid. R_feedback_s, R_yoked_s: restricted mean capture times in seconds, including 60 s for non-captures. capture_feedback, capture_yoked: capture fractions in [0,1]. The zero-delay rows coincide because they reuse one baseline seed.

### data/feedback_trials.csv — 13,824 rows

condition, delay_tau_R, seed: same meanings. pair_id: donor/replay pair index. feedback_time_s, yoked_time_s: first grid capture time or 60 s. feedback_captured, yoked_captured: 0/1 event flags, distinguish censoring from a capture at the horizon. Resample pairs together. Y replays F’s commands but has independent initial heading and noise.

### data/msd.csv — 101 rows

time_s: elapsed time from 0 to 10 s. msd_um2: mean squared displacement in μm² across 6000 free swimmers. standard_error_um2: particle-level standard error. theory_um2: independent analytical Equation 3. n_trajectories: 6000. Adjacent time points are correlated. Ensemble integration step is 0.01 s.

### data/orientation_correlation.csv — 101 rows

time_s: elapsed time. correlation: ensemble mean cos[θ(t)−θ(0)] for free swimmers. standard_error: particle-level standard error. theory: exp(−time_s/2.58). Correlations can be negative from finite-sample variation.

### data/trajectories.csv — 606 rows

particle_id: 1–6. time_s: 0–10 s in 0.1 s output increments. x_um, y_um: position in μm. theta_rad: unwrapped heading in radians. All start at the origin; these are free swimmers, not controlled target trials.

### data/survival.csv — 1204 rows

condition: heading_age. delay_tau_R: 0, .5, 1 or 3. time_s: 0–60 s in 0.2 s increments. S_feedback, S_yoked: fraction not captured by t, in [0,1], with all non-captures retained at 60 s. Time-grid integration of these sampled curves is only approximate; calculate exact restricted means from trial rows.

## Figures and provenance

Figures 1–8 are original plots corresponding to the PDF captions; Figure 8 is on manuscript page 11. Figure 9 is an idealized Janus-motor illustration and Figure 10 diagrams the delayed-feedback/replay loop. Both additional schematics are synthetic illustrations, not measurements or validated mechanisms. Background sources are listed in references.md. No external figure was copied.

## Model boundaries

The model is planar, phenomenological and uncalibrated. D_t and τ_R are assigned independently; they are not a calibrated Stokes-sphere pair. The heading error is assumed to be 10° SD. No chemistry, energetic cost, experimental result, 3D generalization or universal information lifetime is established. No capture step-size convergence study has been performed. The example half-value delay in the proposed plan was not forced into these results.

"""Independent synthetic Janus fixture; never experimental measurements.

Run from any directory with Python, NumPy and SciPy. All paths are relative
to this file. Seeds, solver settings and dependency versions are exported.
"""
from pathlib import Path
import csv
import json
import platform
import numpy as np
import scipy
from scipy.optimize import curve_fit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'package' / 'data'
P = dict(tau_R_s=2.58, D_t_um2_per_s=0.29, v_um_per_s=10.,
         v_max_um_per_s=14., K_wt_pct=2., start_um=30., capture_um=5.,
         horizon_s=60., dt_s=0.02, control_interval_s=0.2,
         heading_noise_deg=10., gain_per_s=2., max_turn_rad_per_s=4.,
         trials_per_arm=512, bootstrap_replicates=400)
DELAYS = [0., 0.125, 0.25, 0.5, 0.75, 1., 1.5, 2., 3.]
CONDITIONS = ['heading_age', 'position_age', 'both_age']


def write_csv(name, columns, rows):
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / name).open('w', newline='') as f:
        w = csv.writer(f)
        w.writerow(columns)
        w.writerows(rows)


def msd(t, tau=2.58, v=10., diffusion=0.29):
    t = np.asarray(t)
    return 4 * diffusion * t + 2 * v*v * tau*tau * (t/tau + np.expm1(-t/tau))


def speed(c, vmax, k):
    return vmax * np.asarray(c) / (k + np.asarray(c))


def wrap(a):
    return (a + np.pi) % (2*np.pi) - np.pi


def feedback(condition, delay, seed, dt=None, n=None):
    """Sample-and-hold bounded steering, with a paired open-loop replay arm.

    Y receives F's entire command history but has independent initial heading
    and Brownian noise. Both arms keep evolving after first contact to avoid
    truncating the donor command history. Pre-t=0 history is frozen at t=0.
    First contact is checked at grid endpoints; no Brownian bridge correction.
    """
    dt = P['dt_s'] if dt is None else dt
    n = P['trials_per_arm'] if n is None else n
    rng = np.random.default_rng(seed)
    steps = round(P['horizon_s'] / dt)
    interval = round(P['control_interval_s'] / dt)
    lag = round(delay * P['tau_R_s'] / dt)
    x = np.zeros((2, n, 2)); x[:, :, 0] = P['start_um']
    theta = rng.uniform(-np.pi, np.pi, (2, n))
    hx = np.empty((steps+1, n, 2)); ht = np.empty((steps+1, n))
    hx[0], ht[0] = x[0], theta[0]
    times = np.full((2, n), P['horizon_s'])
    captured = np.zeros((2, n), dtype=bool)
    for k in range(steps):
        if k % interval == 0:
            old = max(0, k-lag)
            pos = hx[old] if condition in ['position_age', 'both_age'] else x[0]
            head = ht[old] if condition in ['heading_age', 'both_age'] else theta[0]
            measured = head + rng.normal(0, np.deg2rad(P['heading_noise_deg']), n)
            desired = np.arctan2(-pos[:, 1], -pos[:, 0])
            command = np.clip(P['gain_per_s'] * wrap(desired-measured),
                              -P['max_turn_rad_per_s'], P['max_turn_rad_per_s'])
        # Euler-Maruyama, using the pre-step orientation for translation.
        direction = np.stack([np.cos(theta), np.sin(theta)], axis=-1)
        x += P['v_um_per_s'] * direction * dt + rng.normal(
            0, np.sqrt(2*P['D_t_um2_per_s']*dt), x.shape)
        theta += command[None, :] * dt + rng.normal(
            0, np.sqrt(2*dt/P['tau_R_s']), theta.shape)
        ht[k+1], hx[k+1] = theta[0], x[0]
        hit = np.linalg.norm(x, axis=-1) <= P['capture_um']
        new = hit & ~captured
        times[new] = (k+1)*dt
        captured |= hit
    return times, captured, lag*dt


def generate():
    rng = np.random.default_rng(20261109)
    rows = []
    for c in [0., .5, 1., 2., 5., 10.]:
        mean = float(speed(c, 14, 2))
        for j in range(30):
            rows.append([f'c{c:g}_p{j+1:02}', c,
                         max(0., rng.normal(mean, .25+.05*mean)), 1200, 25.])
    write_csv('speed_vs_fuel.csv', ['particle_id', 'h2o2_wt_pct', 'speed_um_per_s',
                                  'n_frames', 'temperature_C'], rows)
    a = np.array([[r[1], r[2]] for r in rows])
    fit, cov = curve_fit(speed, a[:, 0], a[:, 1], p0=[14, 2], bounds=(0, np.inf))

    # Independent free-swimming ensemble: MSD relative to each initial position.
    rng = np.random.default_rng(20261110)
    count, dt, steps = 6000, .01, 1000
    x = np.zeros((count, 2)); theta = rng.uniform(-np.pi, np.pi, count)
    tracks, mrows, crows = [], [], []
    initial = theta.copy()
    for k in range(steps+1):
        if k % 10 == 0:
            t = k*dt; squared = np.sum(x*x, axis=1)
            mrows.append([t, squared.mean(), squared.std(ddof=1)/np.sqrt(count),
                          float(msd(t)), count])
            corr = np.cos(theta-initial)
            crows.append([t, corr.mean(), corr.std(ddof=1)/np.sqrt(count), np.exp(-t/2.58)])
            for j in range(6):
                tracks.append([j+1, t, *x[j], theta[j]])
        if k == steps:
            break
        x += 10*np.stack([np.cos(theta), np.sin(theta)], axis=-1)*dt
        x += rng.normal(0, np.sqrt(2*.29*dt), x.shape)
        theta += rng.normal(0, np.sqrt(2*dt/2.58), count)
    write_csv('msd.csv', ['time_s', 'msd_um2', 'standard_error_um2', 'theory_um2', 'n_trajectories'], mrows)
    write_csv('orientation_correlation.csv', ['time_s', 'correlation', 'standard_error', 'theory'], crows)
    write_csv('trajectories.csv', ['particle_id', 'time_s', 'x_um', 'y_um', 'theta_rad'], tracks)
    tau_fit, _ = curve_fit(lambda t, tau: msd(t, tau),
                           np.array(mrows)[1:, 0], np.array(mrows)[1:, 1], p0=[2.58])

    summary, trials, survival = [], [], []
    for ci, cond in enumerate(CONDITIONS):
        for di, delay in enumerate(DELAYS):
            # Common zero-delay baseline, as the three models coincide at zero.
            seed = 51000 if delay == 0 else 51000 + 100*ci + di
            times, captured, effective = feedback(cond, delay, seed)
            rf, ry = times.mean(axis=1); g = 1-rf/ry
            brng = np.random.default_rng(seed+900000)
            idx = brng.integers(0, P['trials_per_arm'],
                               (P['bootstrap_replicates'], P['trials_per_arm']))
            # Resample pairs because the replay command is shared within a pair.
            bg = 1-times[0, idx].mean(axis=1)/times[1, idx].mean(axis=1)
            lo, hi = np.quantile(bg, [.025, .975])
            summary.append([cond, delay, g, lo, hi, P['trials_per_arm'], seed,
                            effective, rf, ry, captured[0].mean(), captured[1].mean()])
            for j in range(P['trials_per_arm']):
                trials.append([cond, delay, j+1, times[0,j], int(captured[0,j]),
                               times[1,j], int(captured[1,j]), seed])
            if cond == 'heading_age' and delay in [0, .5, 1, 3]:
                for t in np.arange(0, 60.01, .2):
                    survival.append([cond, delay, float(t),
                        np.mean(~captured[0] | (times[0] > t)),
                        np.mean(~captured[1] | (times[1] > t))])
            print(f'{cond:14} delay={delay:5g} G={g:.3f}', flush=True)
    write_csv('feedback_delay.csv', ['condition', 'delay_tau_R', 'G', 'ci_low', 'ci_high',
        'n_trials', 'seed', 'effective_delay_s', 'R_feedback_s', 'R_yoked_s',
        'capture_feedback', 'capture_yoked'], summary)
    write_csv('feedback_trials.csv', ['condition','delay_tau_R','pair_id','feedback_time_s',
        'feedback_captured','yoked_time_s','yoked_captured','seed'], trials)
    write_csv('survival.csv', ['condition','delay_tau_R','time_s','S_feedback','S_yoked'], survival)
    refs = dict(parameters=P, delays_tau_R=DELAYS, conditions=CONDITIONS,
                speed_fit_vmax=float(fit[0]), speed_fit_K=float(fit[1]),
                speed_fit_standard_errors=np.sqrt(np.diag(cov)).tolist(),
                msd_at_tau_R_um2=float(msd(2.58)), msd_fit_tau_R_s=float(tau_fit[0]),
                n_speed_rows=180, n_feedback_rows=27,
                n_feedback_trial_pairs=len(trials),
                synthetic=True, peer_reviewed=False,
                data_seeds={'speed':20261109, 'free_motion':20261110},
                versions={'python':platform.python_version(), 'numpy':np.__version__,
                          'scipy':scipy.__version__})
    (ROOT / 'truth' / 'reference_values.json').write_text(json.dumps(refs, indent=2)+'\n')
    return refs


if __name__ == '__main__':
    generate()

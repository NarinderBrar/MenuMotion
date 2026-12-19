"""Build manuscript, figures, narration and ZIPs from the generated CSVs.

Uses Matplotlib's PDF backend with embedded TrueType fonts, so no TeX
installation is needed and manuscript text remains extractable.
"""
from pathlib import Path
import csv
from datetime import datetime, timezone
import json
import textwrap
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from generate_data import ROOT, DATA, msd, speed
from build_schematics import build_schematics
from package_fixture import build_upload

EDITORIAL = ROOT / "editorial"

PKG = ROOT / 'package'
FIG = PKG / 'figures'
BLUE, ORANGE, GREEN = '#176b92', '#ca6630', '#35806a'
plt.rcParams.update({'font.family':'DejaVu Sans', 'font.size':10,
    'axes.spines.top':False, 'axes.spines.right':False,
    'axes.prop_cycle':matplotlib.cycler(color=[BLUE, ORANGE, GREEN]),
    'pdf.fonttype':42, 'ps.fonttype':42, 'savefig.facecolor':'white'})


def read(name):
    with (DATA / name).open() as f:
        return list(csv.DictReader(f))


def col(rows, key):
    return np.array([float(r[key]) for r in rows])


def figure(name, draw):
    fig, ax = plt.subplots(figsize=(7.5, 3.7), constrained_layout=True)
    draw(ax)
    ax.grid(alpha=.15)
    ax.set_title('SYNTHETIC TEST DATA / MODEL OUTPUT', fontsize=9, loc='right', color='#666666')
    fig.savefig(FIG / name, dpi=180)
    plt.close(fig)


REFERENCES = [
 ('Howse et al. (2007). Self-motile colloidal particles: from directed propulsion to random walk. PRL 99, 048102.', 'https://arxiv.org/abs/0706.4406'),
 ('Bechinger et al. (2016). Active particles in complex and crowded environments. RMP 88, 045006.', 'https://arxiv.org/abs/1602.00081'),
 ('Romanczuk et al. (2012). Active Brownian particles: from individual to collective stochastic dynamics. EPJ ST 202, 1–162.', 'https://arxiv.org/abs/1202.2442'),
 ('Golestanian, Liverpool & Ajdari (2005). Propulsion of a molecular machine by asymmetric distribution of reaction products. PRL 94, 220801.', 'https://arxiv.org/abs/cond-mat/0701169'),
 ('Golestanian, Liverpool & Ajdari (2007). Designing phoretic micro- and nano-swimmers. NJP 9, 126.', 'https://arxiv.org/abs/cond-mat/0701168'),
 ('Ebbens & Howse (2010). In pursuit of propulsion at the nanoscale. Soft Matter 6, 726–738.', 'https://pubs.rsc.org/en/content/articlelanding/2010/sm/b918598d'),
 ('Buttinoni et al. (2012). Active Brownian motion tunable by light. J. Phys.: Condens. Matter 24, 284129.', 'https://arxiv.org/abs/1110.2202'),
 ('Ramaswamy (2010). The mechanics and statistics of active matter. Annual Review of Condensed Matter Physics 1, 323–345.', 'https://arxiv.org/abs/1004.1933'),
 ('Cates & Tailleur (2015). Motility-induced phase separation. Annual Review of Condensed Matter Physics 6, 219–244.', 'https://arxiv.org/abs/1406.3533'),
 ('Sagawa & Ueda (2010). Generalized Jarzynski equality under nonequilibrium feedback control. PRL 104, 090602.', 'https://arxiv.org/abs/0907.4914'),
 ('Sagawa & Ueda (2012). Nonequilibrium thermodynamics of feedback control. PRE 85, 021104.', 'https://arxiv.org/abs/1105.3262'),
 ('Seifert (2012). Stochastic thermodynamics, fluctuation theorems and molecular machines. Reports on Progress in Physics 75, 126001.', 'https://arxiv.org/abs/1205.4176'),
 ('Seifert (2019). From stochastic thermodynamics to thermodynamic inference. Annual Review of Condensed Matter Physics 10, 171–192.', 'https://doi.org/10.1146/annurev-conmatphys-031218-013554'),
 ('Fodor, Jack & Cates (2022). Irreversibility and biased ensembles in active matter: insights from stochastic thermodynamics. Annual Review of Condensed Matter Physics 13, 215–238.', 'https://doi.org/10.1146/annurev-conmatphys-031720-032419'),
 ('Kopp & Klapp (2024). Heat production in a stochastic system with nonlinear time-delayed feedback. PRE 110, 054126.', 'https://doi.org/10.1103/PhysRevE.110.054126'),
]


def build():
    FIG.mkdir(exist_ok=True)
    EDITORIAL.mkdir(exist_ok=True)
    build_schematics()
    refs = json.loads((ROOT/'truth/reference_values.json').read_text())
    s, m, corr = read('speed_vs_fuel.csv'), read('msd.csv'), read('orientation_correlation.csv')
    fb, tr, surv = read('feedback_delay.csv'), read('trajectories.csv'), read('survival.csv')
    h = [r for r in fb if r['condition']=='heading_age']
    g0, g05, g3 = [float(next(r['G'] for r in h if float(r['delay_tau_R'])==d)) for d in [0,.5,3]]

    def design(ax):
        c = np.linspace(0,10,150)
        ax.plot(c, speed(c,14,2)); ax.scatter([0,.5,1,2,5,10], speed(np.array([0,.5,1,2,5,10]),14,2))
        ax.set(xlabel='Assumed H₂O₂ concentration (wt%)', ylabel='Generating speed (μm/s)')
    figure('fig1_design.png', design)
    def distribution(ax):
        groups = [col([r for r in s if float(r['h2o2_wt_pct'])==c], 'speed_um_per_s') for c in [0,.5,1,2,5,10]]
        ax.boxplot(groups, tick_labels=['0','.5','1','2','5','10'], showfliers=True)
        ax.set(xlabel='Assumed H₂O₂ concentration (wt%)', ylabel='Synthetic speed (μm/s)')
    figure('fig2_distributions.png', distribution)
    def trajectories(ax):
        for i in range(1,7):
            rows = [r for r in tr if int(r['particle_id'])==i]
            ax.plot(col(rows,'x_um'),col(rows,'y_um'),label=f'{i}')
        ax.set(xlabel='x (μm)',ylabel='y (μm)',aspect='equal')
    figure('fig3_trajectories.png',trajectories)
    def speedplot(ax):
        ax.scatter(col(s,'h2o2_wt_pct'),col(s,'speed_um_per_s'),alpha=.3,s=12,label='Synthetic observations')
        c = np.linspace(0,10,200)
        ax.plot(c,speed(c,refs['speed_fit_vmax'],refs['speed_fit_K']),label='Fitted saturation law')
        ax.set(xlabel='Assumed H₂O₂ concentration (wt%)',ylabel='Speed (μm/s)'); ax.legend(frameon=False)
    figure('fig4_speed.png',speedplot)
    def msdplot(ax):
        ax.plot(col(m,'time_s'),col(m,'theory_um2'),label='Equation 3')
        ax.errorbar(col(m,'time_s')[::5],col(m,'msd_um2')[::5],
                    yerr=1.96*col(m,'standard_error_um2')[::5],fmt='o',ms=3,label='Simulated mean ± 1.96 SE')
        ax.set(xlabel='Elapsed time (s)',ylabel='MSD (μm²)'); ax.legend(frameon=False)
    figure('fig5_msd.png',msdplot)
    def correlation(ax):
        ax.plot(col(corr,'time_s'),col(corr,'theory'),label='exp(−t / τ_R)')
        ax.plot(col(corr,'time_s')[::4],col(corr,'correlation')[::4],'o',ms=3,label='Free-swimmer ensemble')
        ax.set(xlabel='Elapsed time (s)',ylabel='Heading correlation'); ax.legend(frameon=False)
    figure('fig6_correlation.png',correlation)
    def gain(ax):
        for cond in ['heading_age','position_age','both_age']:
            rows = [r for r in fb if r['condition']==cond]
            x,y = col(rows,'delay_tau_R'), col(rows,'G')
            line, = ax.plot(x,y,'o-',ms=4,label=cond.replace('_',' '))
            ax.fill_between(x,col(rows,'ci_low'),col(rows,'ci_high'),color=line.get_color(),alpha=.15)
        ax.axhline(0,color='gray',lw=.7)
        ax.set(xlabel='Requested measurement age / τ_R',ylabel='G = 1 − R_F / R_Y'); ax.legend(frameon=False,fontsize=8)
    figure('fig7_feedback.png',gain)
    def survival(ax):
        for d in [0,.5,1,3]:
            rows = [r for r in surv if float(r['delay_tau_R'])==d]
            ax.step(col(rows,'time_s'),col(rows,'S_feedback'),where='post',label=f'Feedback: age {d:g} τ_R')
        base=[r for r in surv if float(r['delay_tau_R'])==0]
        ax.step(col(base,'time_s'),col(base,'S_yoked'),where='post',color='#555555',ls='--',label='Yoked: zero-age donor')
        ax.set(xlabel='Time (s)',ylabel='Fraction not yet captured',ylim=(0,1.02)); ax.legend(frameon=False,fontsize=8)
    figure('fig8_survival.png',survival)

    pages = manuscript_pages(refs, g0, g05, g3)
    render_manuscript(pages, PKG/'manuscript.pdf', ROOT/'src/manuscript.md')

    scenes = [
      (1,0,10,'The question','Illustration','Manuscript p. 1',
       'How long does steering information stay useful? This synthetic study follows a simulated Janus micromotor trying to reach a target.'),
      (2,10,30,'Fuel to motion','Illustration','Manuscript pp. 3–4; Figure 1',
       'A Janus particle has two different faces. Chemical fuel can drive motion, while random rotation changes its heading. Here, we assign a simple fuel response: speed rises with concentration and gradually levels off. Every observation you see was generated by code.'),
      (3,30,55,'Speed against fuel','Synthetic data','speed_vs_fuel.csv; manuscript pp. 5–6; Figure 4',
       f'The dataset contains one hundred and eighty artificial particle speeds across six fuel levels. The generating curve has a maximum of fourteen micrometres per second. At five weight percent fuel, it gives ten. The fitted maximum is {refs["speed_fit_vmax"]:.1f}. Scatter represents added synthetic observation noise, rather than variation measured in a laboratory.'),
      (4,55,75,'Motion and memory','Model output','msd.csv; orientation_correlation.csv; manuscript pp. 8–9',
       'In the free-motion model, a heading loses correlation over a characteristic time of two point five eight seconds. The simulated spreading agrees approximately with an analytical reference. That comparison checks the free-motion calculation; it does not validate a real motor or its chemistry.'),
      (5,75,105,'When information ages','Model output','feedback_delay.csv; manuscript p. 10; Figure 7',
       f'Next, a controller steers using current or delayed measurements. Each feedback trajectory is compared with a replay that receives the same commands but has independent motion. We compare restricted mean capture times over sixty seconds. For aged headings, the resulting performance score is {g0:.2f} with fresh information and {g3:.2f} at three rotation times. Shaded bands show simulation sampling uncertainty.'),
      (6,105,125,'Model and limits','Model output','Manuscript pp. 9–11; Equation 6',
       'The score measures a navigation advantage, not energy extracted from information. It depends on this controller, target and observation window. These two-dimensional results are synthetic, have not been peer reviewed, and make no claim about experimental performance. The data and code make each plotted result traceable.')
    ]
    output=['# Voiceover script — synthetic Janus feedback study',
       'Target duration: 125 seconds. English; calm, clear scientific narration. Times are editorial targets, not timings measured from an audio recording. No voice recording is included.',
       'Keep “Synthetic study — simulated data” visible throughout. The title card must include “Synthetic Test Manuscript”. Read only the quoted narration; scene directions and sources are not spoken.',
       'Pronunciation: Janus = JAY-nus; μm/s = micrometres per second; τ_R = rotation time. Pause briefly around numbers.']
    scene_json=[]
    for i,start,end,title,label,source,narration in scenes:
        words=len(narration.split())
        output += [f'\n## Scene {i}: {title} ({start:03d}–{end:03d} s)',
                   f'On-screen label: **{label} — synthetic**. Source: {source}.',
                   '> '+narration,
                   f'{words} words; target slot {end-start} s.']
        scene_json.append(dict(scene_id=i,start_s=start,end_s=end,title=title,
            evidence_label=label,synthetic=True,source=source,narration=narration,word_count=words))
    total=sum(s['word_count'] for s in scene_json)
    output += [f'\nTotal: {total} spoken words; approximately {total/125*60:.0f} words/minute across 125 s. Actual duration depends on the recording.',
       '\nVisual direction: title card; assigned speed curve; scatter and fit; MSD and heading memory; delayed-feedback curves; equation and limitations. Use the supplied original plots. A Janus close-up, if later added, must be labeled Illustration.']
    (EDITORIAL/'voiceover_script.md').write_text('\n\n'.join(output)+'\n')
    (EDITORIAL/'voiceover_script.txt').write_text('\n\n'.join(s['narration'] for s in scene_json)+'\n')
    (EDITORIAL/'storyboard.json').write_text(json.dumps(scene_json,indent=2)+'\n')
    # References are separate, with a traceable primary landing page per entry.
    (PKG/'references.md').write_text('# Background references\n\nMetadata and abstracts checked on 2026-11-09 using publisher/author repository records. No borrowed figures or source passages are reproduced. No citation validates this synthetic dataset.\n\n'+
       '\n\n'.join(f'{i}. {c} [Source]({u})' for i,(c,u) in enumerate(REFERENCES,1))+'\n')
    write_instructions(refs)
    # Curated answer keys are maintained separately from generated inputs.
    build_upload()
    print(f'Built 12-page manuscript, 10 figures and {total}-word editorial narration.',flush=True)


def manuscript_pages(refs, g0, g05, g3):
    pages = [
      ('Information Lifetime in Delayed-Feedback\nSteering of a Catalytic Janus Micromotor', [
       ('Synthetic Test Manuscript', 'Fictional authors: Mira Example and Arun Placeholder. Fictional affiliation: Demonstration Institute for Synthetic Active Matter. Prepared for MenuMotion pipeline testing; not peer reviewed.'),
       ('Synthetic-data notice', 'Every observation and numerical result in this manuscript was generated by code. No particle was fabricated, no chemical experiment was conducted, and no human participant was involved. The fictional author names do not identify real researchers.'),
       ('Abstract', f'We construct a reproducible two-dimensional active Brownian fixture to study the functional value of delayed steering information. A fuel series contains 180 artificial speed observations. Its generating saturation parameters are v_max = 14 μm/s and K = 2 wt%. Free-swimmer trajectories are compared with an analytical mean-squared displacement (MSD). A bounded steering controller is then compared with an open-loop replay control over a 60 s horizon. Across 27 model conditions, heading-age feedback has G = {g0:.3f} at zero delay, {g05:.3f} at 0.5 τ_R and {g3:.3f} at 3 τ_R. These are model-specific navigation results, not work extraction or experimental evidence.'),
       ('Keywords', 'Synthetic fixture; Janus micromotor; active Brownian motion; delayed feedback; restricted mean first-passage time; scientific provenance.')], None, ''),
      ('1. Introduction: motion, memory and evidence',[
       ('Physical background', 'Chemically propelled colloids provide a setting for distinguishing persistent short-time motion from long-time spreading [1,2]. Janus surface asymmetry motivates a direction of propulsion, while phoretic models relate surface activity and mobility to swimming [4,5]. Reviews discuss both propulsion mechanisms and external control [6]. The present fixture adopts a phenomenological speed rather than solving a reaction or hydrodynamic boundary-value problem.'),
       ('A deliberately narrow question', 'If a controller receives an old estimate of a swimmer’s heading, how useful is that estimate for reaching a target? This question concerns navigation performance. It does not require, and cannot establish, conversion of information into thermodynamic work. The cost of measurement, actuation and fuel consumption is outside the model. Thermodynamic feedback relations require additional physical accounting [10–14].'),
       ('What is new in this fixture', 'The contribution is a small, inspectable evaluation package for manuscript-to-video production. The exact same CSV files feed the manuscript figures and narration. A withheld reference file records generating parameters and numerical results. Any downstream system should retain the distinction between synthetic observations, model output and explanatory illustrations.'),
       ('Relation to active-matter literature', 'Active Brownian models offer a compact description of stochastic self-propulsion [2,3,8]. Other actuation mechanisms, including light-driven motion, demonstrate why the physical implementation must be specified separately [7]. Collective effects such as motility-induced phase separation [9] are outside this single-particle model. We do not infer them from the trajectories here.'),
       ('Hypothesis and scope', 'The qualitative hypothesis is that stale heading information can reduce navigation performance. No universal lifetime, exponential law for G, or half-value delay is imposed. Delay is scanned while holding the controller and speed fixed. A decline, plateau or local increase is reported as generated rather than edited into a monotone story.')],None,''),
      ('2. Synthetic experimental design',[
       ('Assumed particle and medium', 'The narrative concerns a nominal 1.5 μm diameter Janus sphere in a water-like medium. We assign D_t = 0.29 μm²/s and τ_R = 2.58 s independently as fixture parameters. These approximate values are not a calibrated hydrodynamic pair and do not establish a particular viscosity or temperature-dependent rotational drag. Motion is restricted to a plane.'),
       ('Fuel series', 'Six nominal peroxide concentrations are used: 0, 0.5, 1, 2, 5 and 10 wt%, with 30 independent artificial particles per level. Concentration is a data coordinate only; this document contains no experimental handling protocol. Figure 1 gives the deterministic generating curve before observation noise.'),
       ('Speed law: Equation 4', 'v(c) = v_max c / (K + c). The constants are v_max = 14 μm/s and K = 2 wt%. Therefore v(5 wt%) = 10 μm/s. The formula is an assigned phenomenological relation, not an inferred chemical mechanism [1,6].')], 'fig1_design.png','Figure 1. Assigned fuel-to-speed relation and sampled fuel levels. All values are synthetic; this curve is a generating assumption, not a measurement.'),
      ('2.1. Observation model and uncertainty',[
       ('Independent artificial observations', 'For each particle, the reported speed is max(0, v(c) + ε), where ε is an independent zero-mean Gaussian draw with standard deviation 0.25 + 0.05 v(c), in μm/s. Clipping makes the zero-fuel distribution positively biased; it does not imply propulsion without fuel. Each row carries n_frames = 1200 and temperature_C = 25 as assigned metadata, not a real tracking record.'),
       ('Fitting procedure', 'An unweighted nonlinear least-squares fit estimates v_max and K using all 180 rows with positive parameter bounds. Because noise is heteroscedastic and clipping affects zero-fuel observations, covariance-based standard errors are descriptive. The generating parameters and fitted values must be kept distinct. No biological or experimental replicate is represented.'),
       ('Interpretation of Figure 2', 'The within-level spread reflects the specified observation model. A single row represents one synthetic particle-level summary, not 1200 independent speed estimates. Plotting every frame count as an independent replicate would inflate the apparent sample size.')], 'fig2_distributions.png','Figure 2. Synthetic speed distributions at the six fuel levels. Boxes show the interquartile range and median; whiskers use 1.5 IQR and points denote values beyond them.'),
      ('3. Results: fuel-dependent motion',[
       ('Speed fit', f'The generated speed data fit v_max = {refs["speed_fit_vmax"]:.3f} μm/s and K = {refs["speed_fit_K"]:.3f} wt%, compared with assigned values of 14 μm/s and 2 wt%. Figure 4 uses the fitted curve; Figure 1 uses the generating curve. The small difference is sampling variation in an artificial dataset.'),
       ('Free-swimmer trajectories', 'Figure 3 shows six preselected trajectories from the free-motion ensemble at v = 10 μm/s. All six begin at the origin and are shown for ten seconds. The displayed paths are chosen by particle index, not by whether they support a preferred narrative. Curved paths arise from orientation diffusion and translational noise.'),
       ('What the paths cannot show', 'These trajectories contain no steering, target or fuel depletion. Visual persistence does not itself quantify information gain, direction sensing, chemical efficiency or extracted work. Those interpretations would require additional observables and controls.')], 'fig3_trajectories.png','Figure 3. Six free active Brownian trajectories (particle IDs 1–6), simulated at 10 μm/s. Axes share an equal spatial scale; trajectories.csv contains the plotted coordinates.'),
      ('3.1. Saturation and analytical reference',[
       ('Saturation', 'The fitted speed increases over the sampled fuel range while the slope decreases. K is the concentration giving half of the generating maximum speed; it is not a saturation threshold. The finite range does not demonstrate any microscopic chemical rate law.'),
       ('MSD: Equation 3', 'MSD(t) = 4 D_t t + 2 v² τ_R² [t/τ_R − 1 + exp(−t/τ_R)]. This free, unconfined two-dimensional result uses D_θ = 1/τ_R. It must not be applied unchanged to the steered trajectories. At short times the active term is v²t²; at long times the effective translational diffusion is D_t + v²τ_R/2 [2,3].'),
       ('Independent numerical checkpoint', f'With D_t = 0.29 μm²/s, v = 10 μm/s and τ_R = 2.58 s, Equation 3 gives MSD(τ_R) = {refs["msd_at_tau_R_um2"]:.6f} μm². Its rounded value is 492.7 μm². This deterministic reference is separate from any Monte Carlo estimate.')], 'fig4_speed.png','Figure 4. All 180 synthetic particle speeds and their least-squares saturation fit. A point is one artificial particle summary; the curve is not an experimental calibration.'),
      ('4. Model and controller definition',[
       ('Equations 1 and 2', 'dr = v (cos θ, sin θ) dt + sqrt(2 D_t) dW_r. (1)\ndθ = u dt + sqrt(2 D_θ) dW_θ, with D_θ = 1/τ_R. (2)\nW_r has two independent Wiener components; W_θ is independent. Free-motion calculations use u = 0. Euler–Maruyama translation uses the pre-step heading.'),
       ('Parameter table', 'τ_R = 2.58 s; D_θ = 0.387597 s⁻¹; D_t = 0.29 μm²/s; v = 10 μm/s. Target center: (0,0) μm. Initial position: (30,0) μm. Capture radius: 5 μm. Observation horizon: 60 s. Heading readout noise: 10° standard deviation (assumed). Integration step: 0.02 s. Control period: 0.2 s. Steering gain: 2 s⁻¹. Angular-speed cap: 4 rad/s.'),
       ('Sample-and-hold feedback', 'At each control update, the target bearing is atan2(−y_m, −x_m). The command is clip(2 wrap(bearing − θ_m), −4, 4), in rad/s, and remains fixed until the next update. wrap maps angles to [−π,π). Heading measurements add independent Gaussian noise. Position measurements are otherwise exact.'),
       ('Three delay conditions', 'heading_age uses old heading and current position; position_age uses current heading and old position; both_age ages both. Requested delay is a multiple of τ_R and is rounded to the nearest integration step. Before t = 0, history is held at the initial state; no stationary prehistory is assumed. The exported effective_delay_s records the actual grid delay.'),
       ('Yoked comparator', 'For each feedback trajectory F, its comparator Y replays the same angular command at every time step, without using Y’s state. Y has independent initial heading and Brownian noise but the same initial position. Both trajectories continue after first capture, so donor commands remain defined over the full window. Pairing controls the command history, not its energetic cost.'),
       ('Trial design', 'Each delay condition has 512 pairs. Independent condition seeds are recorded, except the identical zero-delay condition shares one seed across all three labels. A delay-specific yoked baseline is used in each ratio. Changing the baseline changes the meaning of G and must be disclosed.')],None,''),
      ('4.1. Free-motion verification',[
       ('Numerical comparison', f'A separate ensemble of 6000 free swimmers is integrated with a 0.01 s step for ten seconds. The MSD is an ensemble displacement from the initial position, not a time-averaged overlapping-lag estimator. With v and D_t fixed, fitting Equation 3 to the ensemble means yields τ_R = {refs["msd_fit_tau_R_s"]:.3f} s; the assigned value remains 2.58 s.'),
       ('Uncertainty and dependence', 'Figure 5 shows mean ± 1.96 standard errors across independent particles at selected times. These approximate pointwise intervals do not account for simultaneous comparisons. Successive times from the same particle are correlated, so a fit treating every time point as independent would overstate precision.'),
       ('Checks and limits', 'The exact reference at τ_R, the initial zero MSD and the nonnegative diffusion coefficient are independently checkable. Agreement of a finite Monte Carlo ensemble with the curve is a consistency check. It does not validate the chemistry, establish feedback-model fidelity, or prove numerical convergence of capture probabilities.')], 'fig5_msd.png','Figure 5. Free-motion ensemble MSD and the analytical reference. Error bars describe Monte Carlo sampling only; msd.csv contains both estimates and the independent closed form.'),
      ('5. Information age and navigation metric',[
       ('Heading memory', 'For a free swimmer, the heading correlation is exp(−t/τ_R), shown in Figure 6 [2,3]. This is an analytical property of rotational diffusion with u = 0. A controlled heading need not obey the same correlation function, and G is not defined as this exponential.'),
       ('Restricted mean: Equation 5', 'R = integral from 0 to T_h of S(t) dt = E[min(T_capture, T_h)]. (5)\nS(t) is the probability that the particle has not yet reached the target disk. A non-captured trial contributes 60 s; it is not discarded. First capture is checked at step endpoints, without a Brownian bridge correction.'),
       ('Navigational value: Equation 6', 'G = 1 − R_F / R_Y. (6)\nPositive G means lower restricted mean capture time under feedback than replay. G can be negative and is never clipped. It is dimensionless performance, not mutual information in bits, chemical efficiency, heat or work.'),
       ('Uncertainty', 'The reported 95% percentile interval resamples the 512 donor/replay pairs together, 400 times. It captures sampling variation under the assigned model. It does not include parameter uncertainty or discretization bias. Delay-dependent feedback and replay times are exported alongside G.')], 'fig6_correlation.png','Figure 6. Free-swimmer heading correlation and exp(−t/τ_R). This analytical memory curve is not a fitted law for feedback performance.'),
      ('5.1. Results: delayed feedback',[
       ('Generated performance', f'For heading_age, G = {g0:.3f} at zero age, {g05:.3f} at 0.5 τ_R and {g3:.3f} at 3 τ_R. Figure 7 shows all three conditions with bootstrap intervals. The observed values determine the claims; the proposed example of a half-value at 0.5 τ_R is not assumed or used as a pass criterion.'),
       ('Reading the comparison', 'Aged position and aged heading enter different parts of the controller, so their curves need not coincide. Saturation of the turn command, target geometry and the finite horizon all influence performance. Any local nonmonotonicity remains visible. These runs support only statements about this specified controller and parameter set.'),
       ('Survival curves', 'The companion Figure 8 in the supplied figures directory shows feedback survival at ages 0, 0.5, 1 and 3 τ_R, plus the zero-age replay baseline. Survival is the not-yet-captured fraction, including trials censored at the horizon. It is a navigation statistic, not particle viability.')], 'fig7_feedback.png','Figure 7. G against requested measurement age for 27 condition–delay combinations. Shading is a pointwise 95% paired bootstrap interval; numerical rows and effective delays are exported.'),
      ('6. Discussion and limitations',[
       ('Supported conclusion', 'This synthetic example connects fuel-dependent speed, free rotational memory and controller-specific navigation performance. The useful lifetime of a measurement depends on the state component being aged, actuator limits, target geometry and the performance metric. A single universal expiration time cannot be inferred from this fixture.'),
       ('Thermodynamic caution', 'Directed motion alone does not show information-to-work conversion. Chemical propulsion supplies energy; the steering actuator is an additional drive. No fuel consumption, actuation work, heat flow, load or information-processing cost was calculated. Thermodynamic feedback theory [10–14] and delayed-feedback heat production [15] provide background, not validation of this navigation model.'),
       ('Numerical limits', 'The Euler–Maruyama step, discrete capture checks and frozen prehistory are part of the fixture definition. No full step-size convergence study or experimental calibration has been performed. Confidence intervals quantify finite-ensemble uncertainty only. Use the independent closed-form references to test arithmetic; do not treat this package as a validated simulator for new conditions.'),
       ('Physical limits', 'The point-particle planar model omits walls, hydrodynamic coupling, fuel depletion, drift, out-of-plane rotation, localization errors and a realizable steering mechanism. The independently assigned translational and rotational coefficients need not match one ideal Stokes sphere. In particular, the findings do not establish three-dimensional performance or behavior outside the parameter table.'),
       ('Evaluation use', 'The package is intended for private or staging tests of evidence extraction, source-linked plotting and honest narration. All synthetic provenance must remain visible. The speed CSV can emulate a measurement-shaped input, but it must never be presented as experimental recorded data. No public MenuMotion publication is authorized by this fixture.')], 'fig8_survival.png','Figure 8. Fraction not yet captured. Solid lines: feedback at four heading ages. Dashed line: replay paired with zero-age feedback. The full tables retain delay-specific replay baselines.'),
      ('References and data availability',[],None,'')
    ]
    # Page 11 has a figure; keep its text compact enough for that fixed layout.
    pages[10][1][:] = [pages[10][1][i] for i in [0,1,2]]
    pages[10][1][0] = ('Supported conclusion', 'The useful age of a measurement depends on which state component is delayed, actuator limits, target geometry and the performance metric. These synthetic runs do not establish a universal information lifetime.')
    pages[10][1][2] = ('Numerical limits', 'Discrete capture checks, frozen prehistory and finite integration steps are fixture choices. No full step-size convergence study was performed. Bootstrap intervals cover sampling uncertainty only. Analytical agreement for free motion does not validate the controlled dynamics.')
    pages[10][1].append(('Scope and availability', 'The planar point-particle model omits walls, fuel depletion and out-of-plane rotation. Results do not establish performance in 3D or outside the assigned parameters. All data are synthetic and provided for private/staging evaluation only. No real experiment, scientific peer review or public publication is claimed.'))

    return pages


def render_manuscript(pages, pdf_path, source_path=None, annotate=None):
    manuscript_md = ['# '+pages[0][0].replace('\n',' '), '## Synthetic Test Manuscript']
    with PdfPages(pdf_path, metadata={'Title':pages[0][0].replace('\n',' ')+' (Synthetic Test Manuscript)',
             'Author':'Fictional demonstration authors', 'Subject':'Synthetic test fixture; not peer reviewed',
             'CreationDate':datetime(2026,11,9,tzinfo=timezone.utc),
             'ModDate':datetime(2026,11,9,tzinfo=timezone.utc)}) as pdf:
        for number, (title, sections, image_name, caption) in enumerate(pages,1):
            fig = plt.figure(figsize=(8.27,11.69),facecolor='white')
            fig.text(.09,.96,'MenuMotion  /  SYNTHETIC TEST MANUSCRIPT',fontsize=8,color=BLUE)
            title_size = 17 if number==1 else 17
            title_wrapped = '\n'.join(textwrap.wrap(title.replace('\n',' '),57))
            fig.text(.09,.916,title_wrapped,fontsize=title_size,weight='bold',va='top',color='#17354a')
            y = .916 - .029*len(title_wrapped.splitlines()) - .025
            manuscript_md.append(f'\n<!-- PDF page {number} -->\n')
            if number>1: manuscript_md.append('## '+title)
            if number==12:
                for i,(citation,url) in enumerate(REFERENCES,1):
                    lines=textwrap.wrap(f'[{i}] {citation}',110)
                    fig.text(.09,y,'\n'.join(lines),fontsize=8.1,va='top',linespacing=1.35)
                    y-=len(lines)*.0128
                    fig.text(.09,y,url,fontsize=7.4,color=BLUE,url=url,va='top')
                    y-=.023
                    manuscript_md.append(f'{i}. {citation} {url}\n')
                notice='Data availability: all CSVs, eight original plots and two supplemental illustrations are supplied with this PDF. No narration is supplied. Synthetic data only. Sources were checked through publisher or author repository records; citations provide background, not evidence for the generated results.'
                fig.text(.09,y-.005,textwrap.fill(notice,109),fontsize=8.4,va='top',linespacing=1.4)
                manuscript_md.append('\n'+notice)
            else:
                for heading, body in sections:
                    fig.text(.09,y,heading,fontsize=10.6,weight='bold',va='top',color='#17354a')
                    y-=.022
                    lines=[]
                    for part in body.split('\n'):
                        lines.extend(textwrap.wrap(part,100))
                    fig.text(.09,y,'\n'.join(lines),fontsize=10,va='top',linespacing=1.5)
                    y-=len(lines)*.0178+.019
                    manuscript_md.extend(['### '+heading,body+'\n'])
                lower_limit = .44 if image_name else .09
                if y < lower_limit:
                    raise RuntimeError(f'Text overlaps figure/footer on page {number}: y={y:.3f}')
                if image_name:
                    ax=fig.add_axes([.085,.11,.83,.31]); ax.axis('off')
                    ax.imshow(plt.imread(FIG/image_name))
                    fig.text(.09,.095,textwrap.fill(caption,110),fontsize=8.2,va='top',linespacing=1.35)
                    manuscript_md.append(f'![{caption}](../package/figures/{image_name})\n')
            fig.text(.09,.035,'SYNTHETIC • No experimental measurements • Not peer reviewed',fontsize=8,color='#666666')
            fig.text(.91,.035,f'{number} / 12',fontsize=8,ha='right',color='#666666')
            if annotate is not None:
                annotate(fig, number)
            pdf.savefig(fig); plt.close(fig)
    if source_path is not None:
        source_path.write_text('\n'.join(manuscript_md)+'\n')


def write_instructions(refs):
    content='''# Synthetic Janus feedback fixture — upload instructions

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
'''
    (PKG/'instructions.md').write_text(content)


if __name__=='__main__':
    build()

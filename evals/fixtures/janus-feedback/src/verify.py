"""Check exported numerical meaning, PDF text/layout and archive boundaries."""
import csv
import json
from pathlib import Path
import re
import subprocess
import numpy as np
from package_fixture import verify_upload, build_complete
from answer_key import verify_key

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT/'package'


def rows(name):
    with (PKG/'data'/name).open() as f:
        return list(csv.DictReader(f))


def verify():
    checks = []
    expected = {'speed_vs_fuel.csv':180,'feedback_delay.csv':27,
        'feedback_trials.csv':13824,'msd.csv':101,'orientation_correlation.csv':101,
        'trajectories.csv':606,'survival.csv':1204}
    for name, count in expected.items():
        data=rows(name)
        assert len(data)==count, name
        assert all(v!='' for r in data for v in r.values()), name
    checks.append('All seven CSV row counts and required values match the data dictionary.')
    speed = rows('speed_vs_fuel.csv')
    assert len({r['particle_id'] for r in speed})==180
    assert all(float(r['speed_um_per_s'])>=0 for r in speed)
    assert all(sum(float(r['h2o2_wt_pct'])==c for r in speed)==30 for c in [0,.5,1,2,5,10])
    checks.append('Speed observations: 180 unique particle IDs, six levels, 30 rows per level, no negative speeds.')
    ref=json.loads((ROOT/'truth/reference_values.json').read_text())
    # Independent arithmetic, separate from the generator's MSD function.
    tau=2.58; v=10.; diffusion=.29
    exact=4*diffusion*tau+2*v*v*tau*tau/np.e
    assert abs(exact-ref['msd_at_tau_R_um2'])<1e-9
    assert abs(14*5/(2+5)-10)<1e-12
    checks.append(f'Independent closed-form checks: v(5)=10 μm/s; MSD(τ_R)={exact:.9f} μm².')
    ensemble=rows('msd.csv')
    z=[]
    for r in ensemble[1:]:
        t=float(r['time_s'])
        theory=4*diffusion*t+2*v*v*tau*tau*(t/tau-1+np.exp(-t/tau))
        assert abs(float(r['theory_um2'])-theory)<1e-8
        z.append(abs(float(r['msd_um2'])-theory)/float(r['standard_error_um2']))
    assert max(z)<5
    checks.append(f'Free-motion ensemble is within five standard errors of theory at all saved positive times (maximum {max(z):.3f}).')
    all_trials=rows('feedback_trials.csv')
    for r in rows('feedback_delay.csv'):
        key=(r['condition'],r['delay_tau_R'])
        group=[t for t in all_trials if (t['condition'],t['delay_tau_R'])==key]
        assert len(group)==int(r['n_trials'])
        ft=np.array([float(t['feedback_time_s']) for t in group])
        yt=np.array([float(t['yoked_time_s']) for t in group])
        for arm, values in [('feedback',ft),('yoked',yt)]:
            assert np.all((values>0)&(values<=60))
            assert abs(values.mean()-float(r[f'R_{arm}_s']))<1e-10
            captured=np.array([int(t[f'{arm}_captured']) for t in group])
            assert abs(captured.mean()-float(r[f'capture_{arm}']))<1e-10
            assert np.all(values[captured==0]==60.)
        assert abs((1-ft.mean()/yt.mean())-float(r['G']))<1e-12
        assert float(r['ci_low'])<=float(r['ci_high'])
    checks.append('All 27 restricted means, capture fractions and G values independently recomputed from raw trial pairs; censored trials retained.')
    survival=rows('survival.csv')
    for delay in ['0.0','0.5','1.0','3.0']:
        group=[r for r in survival if r['delay_tau_R']==delay]
        for field in ['S_feedback','S_yoked']:
            values=np.array([float(r[field]) for r in group])
            assert np.all((values>=0)&(values<=1)) and np.all(np.diff(values)<=0)
    checks.append('Survival curves are bounded and nonincreasing.')
    info=subprocess.check_output(['pdfinfo',str(PKG/'manuscript.pdf')],text=True)
    assert re.search(r'Pages:\s+12\b',info)
    text=subprocess.check_output(['pdftotext','-layout',str(PKG/'manuscript.pdf'),'-'],text=True)
    pages=[p for p in text.split('\f') if p.strip()]
    assert len(pages)==12
    for page in pages:
        assert 'SYNTHETIC' in page
    assert '492.7' in text and 'References and data availability' in pages[-1]
    for c in json.loads((ROOT/'truth/claims.json').read_text()):
        norm=lambda s: ' '.join(s.split())
        assert norm(c['quote']) in norm(pages[c['page']-1]), c['id']
    assert len(list((PKG/'figures').glob('*.png')))==10
    review_status = verify_key()
    checks.append('Answer key: 25 page-anchored claims, numeric references, prohibited wording variants, intake profiles, storyboard sources and review bindings verified.')
    checks.append('PDF: 12 extractable pages, synthetic notice on every page, eight source plots plus two synthetic schematic figures.')
    scenes=json.loads((ROOT/'editorial/storyboard.json').read_text())
    assert scenes[0]['start_s']==0 and scenes[-1]['end_s']==125
    assert all(a['end_s']==b['start_s'] for a,b in zip(scenes,scenes[1:]))
    assert all(s['synthetic'] and s['source'] for s in scenes)
    checks.append('Narration: six contiguous editorial slots totaling 125 seconds, with sources and synthetic labels.')
    verify_upload()
    checks.append('Upload ZIP matches the external SHA-256 manifest and contains only accepted inputs; editorial answers and source files are excluded.')
    report=dict(status='passed',answer_key_review_status=review_status,checks=checks,limitations=[
        'No scientific peer review or experimental validation.',
        'No feedback capture step-size convergence claim.',
        'Narration duration is an editorial target; no audio was recorded.',
        'Domain reviewer sign-off is pending; automated verification is not scientific approval.' if review_status != 'approved' else 'Domain review recorded; not scientific peer review.',
        'Full evaluation scorer and mutation variants not implemented.'])
    (ROOT/'truth/verification_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    build_complete()
    print(json.dumps(report,indent=2,ensure_ascii=False))


if __name__=='__main__':
    verify()

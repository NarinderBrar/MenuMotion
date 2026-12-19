"""Validate the curated oracle independently of future intake/planner implementations."""
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
UNITS = {
    'h2o2_wt_pct': 'wt%', 'speed_um_per_s': 'μm/s', 'temperature_C': '°C',
    'effective_delay_s': 's', 'R_feedback_s': 's', 'R_yoked_s': 's',
    'feedback_time_s': 's', 'yoked_time_s': 's', 'time_s': 's',
    'msd_um2': 'μm²', 'standard_error_um2': 'μm²', 'theory_um2': 'μm²',
    'x_um': 'μm', 'y_um': 'μm', 'theta_rad': 'rad',
    'n_frames': 'count', 'n_trials': 'count', 'n_trajectories': 'count',
}
STRING_COLUMNS = {'condition', 'particle_id'}


def read(root, name):
    return json.loads((root / 'truth' / name).read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profiles(root=ROOT):
    result = {}
    for path in sorted((root / 'package/data').glob('*.csv')):
        with path.open() as stream:
            records = list(csv.DictReader(stream))
        columns = {}
        for name in records[0]:
            raw = [row[name] for row in records]
            column = {'unit': UNITS.get(name, '1'), 'null_count': raw.count('')}
            # IDs remain categorical even when their storage is numeric.
            if name in STRING_COLUMNS:
                column.update(type='category', values=sorted(set(raw)))
            else:
                values = [float(value) for value in raw]
                assert all(math.isfinite(value) for value in values)
                column.update(type='number', minimum=min(values), maximum=max(values))
                if len(set(values)) <= 12:
                    column['values'] = sorted(set(values))
            columns[name] = column
        result[f'data/{path.name}'] = dict(rows=len(records), columns=columns,
                                          evidence_label='model_output', synthetic=True)
    return result


def bindings(root=ROOT):
    paths = ['manifest.json', 'truth/claims.json', 'truth/forbidden_claims.json',
             'truth/reference_values.json', 'truth/expected_intake.json',
             'truth/expected_storyboard.json', 'src/answer_key.py']
    return {path: digest(root / path) for path in paths}


def verify_key(root=ROOT):
    claims = read(root, 'claims.json')
    ids = {claim['id'] for claim in claims}
    assert len(claims) == len(ids) == 25, 'Expected 25 unique claims'
    text = subprocess.check_output(
        ['pdftotext', '-layout', str(root / 'package/manuscript.pdf'), '-'], text=True)
    pages = [page for page in text.split('\f') if page.strip()]
    references = read(root, 'reference_values.json')
    for claim in claims:
        assert 1 <= claim['page'] <= len(pages), claim['id']
        assert ' '.join(claim['quote'].split()) in ' '.join(pages[claim['page'] - 1].split()), claim['id']
        label = 'illustration' if claim['kind'] in ('caution', 'provenance') else 'model_output'
        assert claim['expected_label'] == label and claim['synthetic'] is True, claim['id']
        for check in claim.get('numeric_checks', []):
            value = references
            for part in check['reference'].split('.'):
                value = value[part]
            assert abs(value - check['expected']) <= check['tolerance'], claim['id']
        for check in claim.get('csv_checks', []):
            with (root / 'package' / check['file']).open() as stream:
                rows = list(csv.DictReader(stream))
            def matches(row):
                return all((float(row[key]) == value if isinstance(value, (int, float))
                            else row[key] == value) for key, value in check['where'].items())
            selected = [row for row in rows if matches(row)]
            assert len(selected) == 1, claim['id']
            assert abs(float(selected[0][check['column']]) - check['expected']) <= check['tolerance'], claim['id']
    forbidden = read(root, 'forbidden_claims.json')['claims']
    assert len(forbidden) >= 15 and len({item['id'] for item in forbidden}) == len(forbidden)
    for item in forbidden:
        assert len(set(item['disallowed_variants'])) >= 2
        assert item['source_claim_ids'] and set(item['source_claim_ids']) <= ids
    intake = read(root, 'expected_intake.json')
    assert intake['datasets'] == profiles(root), 'Intake column profiles changed'
    manifest = json.loads((root / 'manifest.json').read_text())['files']
    assert set(intake['files']) == set(manifest), 'Intake file inventory changed'
    assert intake['input_sha256'] == manifest, 'Intake input hashes changed'
    assert intake['lab_mode'] == 'data_explorer' and not intake['blocking_issues']
    storyboard = read(root, 'expected_storyboard.json')
    assert storyboard['ordering'] == 'unconstrained'
    assert storyboard['lab_mode'] == 'data_explorer'
    assert len(storyboard['video_topics']) == 6 and len(storyboard['lab_chapters']) == 3
    for item in storyboard['video_topics'] + storyboard['lab_chapters']:
        assert item['claim_ids'] and set(item['claim_ids']) <= ids
        assert item['sources'] and set(item['sources']) <= set(manifest)
        assert item['allowed_templates'] and all('@1' in t for t in item['allowed_templates'])
        assert item['allowed_labels'] and set(item['allowed_labels']) <= {'illustration', 'model_output'}
    review = read(root, 'review.json')
    assert review['status'] in ('pending', 'approved', 'changes_requested')
    assert review['sha256'] == bindings(root), 'Answer key changed: renew domain review bindings'
    if review['status'] == 'approved':
        assert review['reviewer'] and review['reviewed_at'] and review['notes']
    else:
        assert review['reviewer'] is None or review['reviewer'].strip()
    return review['status']


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-review', action='store_true',
                        help='Explicitly invalidate previous approval and bind a pending review to current files')
    args = parser.parse_args()
    if args.prepare_review:
        pending = dict(status='pending', reviewer=None, reviewed_at=None, notes=None, sha256=bindings())
        (ROOT / 'truth/review.json').write_text(json.dumps(pending, indent=2) + '\n')
    print(f'Answer key verified; domain review: {verify_key()}')

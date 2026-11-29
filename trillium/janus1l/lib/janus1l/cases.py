"""The D45 split as track 1-L uses it: janus1f.split (pinned, sealed and locked refusals), the tuning 60, the fold
val (10 lowest-id tuning cases, L-A21), `splits_final.json`, the dataset-718 index (the 620 + the locked 100), and D60.
"""
import json

from janus1f import pins, split

from . import config


class CaseError(RuntimeError):
    """An id where it may not be; refuse."""


def load(path=None, sealed_path=None):
    """janus1f.split.load() plus the tuning 60 (pinned, inside the 620), val10 and D60 (pinned, disjoint)."""
    from segtrain.nnunet_ext import janus1l_rules as R
    sp = split.load(path, sealed_path)
    try:
        sp['tuning60'] = R.tuning60(sp)
        sp['val10'] = R.val10(sp)
    except RuntimeError as e:
        raise CaseError(str(e)) from e
    sp['d60'] = d60(sp)
    return sp


def d60(sp, path=None):
    d = json.load(open(path or config.D60_PATH))
    ids = sorted(d['drift60'])
    if len(ids) != 60 or pins.ids_sha256(ids) != config.D60_SHA256:
        raise CaseError(f'D60 is not the pinned 60 ({config.D60_SHA256[:8]}...); refusing')
    hit = set(ids) & (set(sp['train620']) | set(sp['locked100']) | sp['sealed'])
    if hit:
        raise CaseError(f'D60 overlaps the 620, the locked 100 or the sealed lists: {sorted(hit)[:3]}')
    return ids


def splits_final(sp):
    """L-A21: two identical entries, train = the 620, val = the 10 lowest-id tuning cases."""
    entry = {'train': sorted(sp['train620']), 'val': list(sp['val10'])}
    return [entry, json.loads(json.dumps(entry))]


def check_splits_final(splits, sp):
    if not isinstance(splits, list) or len(splits) != 2 or splits[0] != splits[1]:
        raise CaseError('splits_final.json must hold two identical entries (a1 = fold 0, a2 = fold 1)')
    for e in splits:
        split.refuse_training(list(e['train']) + list(e['val']), sp, 'splits_final.json')
        if sorted(e['train']) != sorted(sp['train620']):
            raise CaseError('splits_final.json train must be the 620')
        if list(e['val']) != list(sp['val10']) or not set(e['val']) <= set(sp['tuning60']):
            raise CaseError('splits_final.json val must be the 10 lowest-id tuning cases (L-A21)')
    return True


def index718(sp, ids=None):
    """The dataset-718 index (master plan §5.3): the 620 + the locked 100. Refuses any sealed or other id."""
    want = sorted(set(sp['train620']) | set(sp['locked100']))
    ids = want if ids is None else sorted(ids)
    bad_sealed = sorted(set(ids) & sp['sealed'])
    if bad_sealed:
        raise CaseError(f'refusing: sealed id(s) in the dataset-718 index: {bad_sealed[:3]}')
    other = sorted(set(ids) - set(want))
    if other:
        raise CaseError(f'refusing: id(s) outside the 620 and the locked 100 in the dataset-718 index: {other[:3]}')
    if ids != want:
        raise CaseError(f'the dataset-718 index holds {len(ids)} ids, not the 720')
    return ids


def refuse_predict(ids, sp, which):
    """predict's inputs: exactly the locked 100, or exactly D60. A sealed, training or tuning id refuses."""
    ids = sorted(ids)
    bad = sorted(set(ids) & sp['sealed'])
    if bad:
        raise CaseError(f'refusing: sealed id(s) in the {which} predict input: {bad[:3]}')
    bad = sorted(set(ids) & set(sp['train620']))
    if bad:
        kind = 'tuning' if set(bad) & set(sp['tuning60']) else 'training'
        raise CaseError(f'refusing: {kind} id(s) in the {which} predict input: {bad[:3]}')
    want = sorted(sp['locked100'] if which == 'locked100' else sp['d60'])
    if ids != want:
        raise CaseError(f'the {which} predict input is not exactly the {len(want)} {which} ids')
    return len(ids)

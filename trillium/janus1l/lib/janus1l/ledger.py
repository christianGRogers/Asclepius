"""The looks ledger of track 1-L (L-A34 #4, L-A38): `$W/looks.json`, opened BEFORE any locked-100 export of the
candidate is scored. 1-F's open-before-score semantics (`trillium/janus1f/lib/janus1f/ledger.py`), with 1-L's order
and no T_L readings: at most two looks in the track, Janus 1-L.1 (C) then Janus 1-L.2 (S). A second entry for the
same model, a third model, or a look out of order refuses.

  python -m janus1l.ledger open --ledger $W/looks.json --model "Janus 1-L.1"     # exit 1 on refusal
  python -m janus1l.ledger read --ledger $W/looks.json
"""
import argparse
import datetime
import json
import os
import sys

MAX_LOOKS = 2
ORDER = ('Janus 1-L.1', 'Janus 1-L.2')


class LedgerError(RuntimeError):
    pass


def read(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        d = json.load(f)
    if not isinstance(d, list):
        raise LedgerError(f'{path} is not a list of looks; refusing')
    return d


def opened(path, model):
    return any(e.get('model') == model for e in read(path))


def open_look(path, model, now=None):
    """Append the look and return its entry; refuse a repeat, a third look, or a look out of order."""
    looks = read(path)
    if model not in ORDER:
        raise LedgerError(f'unknown model {model!r} (the track has {ORDER})')
    if any(e.get('model') == model for e in looks):
        raise LedgerError(f'{model} already opened its look on the locked 100 ({path}); a second run refuses')
    if len(looks) >= MAX_LOOKS:
        raise LedgerError(f'{len(looks)} looks already in {path}; a third look refuses (L-A18)')
    if ORDER.index(model) != len(looks):
        raise LedgerError(f'{model} cannot be look {len(looks) + 1}')
    entry = {'look': len(looks) + 1, 'model': model,
             'opened': (now or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.part'
    with open(tmp, 'w') as f:
        json.dump(looks + [entry], f, indent=1)
    os.replace(tmp, path)
    return entry


def main(argv=None):
    ap = argparse.ArgumentParser(prog='janus1l.ledger')
    ap.add_argument('action', choices=('open', 'read'))
    ap.add_argument('--ledger', required=True)
    ap.add_argument('--model')
    a = ap.parse_args(argv)
    try:
        if a.action == 'read':
            print(json.dumps(read(a.ledger)))
            return 0
        e = open_look(a.ledger, a.model)
    except LedgerError as e:
        print(f'[janus1l] REFUSE: {e}', file=sys.stderr)
        return 1
    print(f"[janus1l] looks ledger: look {e['look']} opened for {e['model']} at {e['opened']} ({a.ledger})")
    return 0


if __name__ == '__main__':
    sys.exit(main())

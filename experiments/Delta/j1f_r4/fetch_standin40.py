"""Janus 1-F round 4 (Delta): fetch the ImageCAS-X segmentations of 40 of the D45 training 620 ONLY, chosen by
smallest sha256('asclepius-j1f-r4-delta-standin:' + id). Every member is checked against the 620 before it is read;
no locked-100, sealed or quality-0 label is fetched. Atlas's fetch_620.py, restricted to the 40.
Usage: python fetch_standin40.py <split_j1l.json> <dest_dir> [n=40]"""
import hashlib, json, os, sys, time
from remotezip import RemoteZip
URL = 'https://zenodo.org/api/records/21887809/files/ImageCAS-X_dataset.zip/content'
SALT = 'asclepius-j1f-r4-delta-standin:'
split, dest = json.load(open(sys.argv[1])), sys.argv[2]
n = int(sys.argv[3]) if len(sys.argv) > 3 else 40
train = sorted(split['train620'])
assert hashlib.sha256('\n'.join(train).encode()).hexdigest() == \
    '1350cb1f50b0080f985835eee0c65b4c8fd1b3b071efadd914c1928863891152'
pick = sorted(train, key=lambda c: hashlib.sha256((SALT + c).encode()).hexdigest())[:n]
nums = {str(int(c[1:]) + 1) for c in pick}
assert not nums & {str(int(c[1:]) + 1) for c in split['locked100']}
os.makedirs(dest, exist_ok=True)
json.dump(sorted(pick), open(os.path.join(dest, 'standin_ids.json'), 'w'))
for attempt in range(30):
    try:
        with RemoteZip(URL) as z:
            names = [m for m in z.namelist() if '/segmentations/' in m and os.path.basename(m).split('.')[0] in nums]
            assert len(names) == n, len(names)
            for m in names:
                p = os.path.join(dest, os.path.basename(m))
                if not os.path.exists(p):
                    open(p + '.part', 'wb').write(z.read(m)); os.replace(p + '.part', p)
        break
    except Exception as e:
        print('retry', repr(e)[:150], flush=True); time.sleep(10)
print('fetched', n)

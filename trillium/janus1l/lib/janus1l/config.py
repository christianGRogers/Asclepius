"""Names, paths and pins of record for Janus 1-L (master plan §5; L-A27, L-A33, L-A38)."""
import os

LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))           # trillium/janus1l/lib
HERE = os.path.dirname(LIB)                                                  # trillium/janus1l
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))                       # the repository
J1F_LIB = os.path.join(ROOT, 'trillium', 'janus1f', 'lib')

DS_ID, DS = 718, 'Dataset718_Janus1L'
SRC_ID, SRC = 715, 'Dataset715_ICX4'
PLANS = 'nnUNetResEncUNetPlans_60G_iso05'
CONF = '3d_fullres'
TRAINER = 'nnUNetTrainer_janus1l'
J0_TRAINER = 'nnUNetTrainerICX4'
J0_MODEL_REL = os.path.join('nnunet_results', SRC, f'{J0_TRAINER}__{PLANS}__{CONF}')
LABELS = {'background': 0, 'LM': 1, 'LAD': 2, 'LCx': 3, 'RCA': 4}           # Janus 0's (D25, territory)

#: Job 0 of record (Trillium 1393305): select.json and t* (L-A27)
SEL = '73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f'
TSTAR = 0.35
#: Rule T's grid (L-A33): 0.600 ... 0.250 by 0.025, folders t{t:.3f}
GRID = tuple(round(0.600 - 0.025 * i, 3) for i in range(15))
#: D60 (L-A15): Delta's drift60.json and its pin
D60_PATH = os.path.join(ROOT, 'experiments', 'Delta', 'j1l_r2', 'drift60.json')
D60_SHA256 = '916e8a18abb5cece9c656522112bec311d34961830a113783ebbafbcf334004e'
#: the scripts of record each mode calls
TE = os.path.join(ROOT, 'experiments', 'Crucible', 'j1l_r1', 'threshold_export.py')
RT = os.path.join(ROOT, 'experiments', 'Delta', 'j1l_r2', 'rule_t.py')
GATE = os.path.join(ROOT, 'experiments', 'Crucible', 'j1l_r3', 'gate.py')
PIPELINE_CHECK = os.path.join(ROOT, 'experiments', 'Crucible', 'j1l_r3', 'pipeline_check.py')
SCORER = os.path.join(ROOT, 'experiments', 'Atlas', 'r9_score_icx4.py')
TERRITORY = os.path.join(ROOT, 'trillium', 'icx4', 'lib', 'territory.py')
SEALED = os.path.join(ROOT, 'trillium', 'sealed_test.json')
#: models of the looks ledger (L-A24, L-A34 #4)
MODEL_C, MODEL_S = 'Janus 1-L.1', 'Janus 1-L.2'
RUNS = {'a1': 0, 'a2': 1}
#: the a1/a2 links: at most two per run (S: three)
TRAIN_LINKS, S_LINKS = 2, 3

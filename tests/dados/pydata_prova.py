"""Usa cada biblioteca do gros-pydata com conta de resultado conhecido (tests/fumaca-pydata.sh; ADR 0041)."""
import os
import sys
import tempfile

import matplotlib
matplotlib.use("Agg")
import control
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow
import pyarrow.parquet as pq
import scipy.optimize
import seaborn as sns
import statsmodels.api as sm
from numpy._core._multiarray_umath import __cpu_features__ as cpu
from sklearn.ensemble import RandomForestRegressor

rng = np.random.default_rng(1)
x = rng.uniform(0, 10, 400)
dados = pd.DataFrame({"x": x, "y": 2 + 3 * x + rng.normal(0, 0.1, 400)})
ajuste = sm.OLS(dados.y, sm.add_constant(dados.x)).fit()
assert np.allclose(ajuste.params, [2, 3], atol=0.05), ajuste.params

g = control.tf([1], [1, 2, 1])
assert np.allclose(g.poles(), [-1, -1], atol=1e-6) and abs(control.dcgain(g) - 1) < 1e-9
assert abs(control.step_response(g, np.linspace(0, 20, 200)).outputs[-1] - 1) < 1e-3

assert abs(scipy.optimize.brentq(lambda v: v ** 2 - 2, 0, 2) - 2 ** 0.5) < 1e-9
assert RandomForestRegressor(20, random_state=1).fit(dados[["x"]], dados.y).score(dados[["x"]], dados.y) > 0.99
a = rng.normal(size=(200, 200))
assert np.allclose(np.linalg.inv(a) @ a, np.eye(200), atol=1e-6)

with tempfile.TemporaryDirectory() as t:
    pq.write_table(pyarrow.Table.from_pandas(dados), f"{t}/d.parquet", compression="zstd")
    pd.testing.assert_frame_equal(pd.read_parquet(f"{t}/d.parquet"), dados)
    sns.scatterplot(dados, x="x", y="y")
    plt.savefig(f"{t}/g.png")
    assert os.path.getsize(f"{t}/g.png") > 5000

print(f"PROVA ok em {sys.prefix}: AVX2 {'sim' if cpu['AVX2'] else 'nao'}; numpy {np.__version__}, pandas {pd.__version__}, "
      f"control {control.__version__}, pyarrow {pyarrow.__version__}")

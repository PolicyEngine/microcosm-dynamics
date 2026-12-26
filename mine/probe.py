import operator
import warnings

import numpy as np

warnings.simplefilter("ignore")


def show(name, call):
    try:
        print(name, "->", repr(call()))
    except Exception as error:
        print(name, "->", type(error).__name__, str(error)[:70])


hidden = np.ma.array(2022, mask=True)
print("numpy", np.__version__)
show("index masked int", lambda: operator.index(hidden))
show("index masked constant", lambda: operator.index(np.ma.masked))
show("index timedelta", lambda: operator.index(np.timedelta64(2022, "Y")))
show("index array of one", lambda: operator.index(np.array([2022])))
part = np.ma.array(0.1, mask=True)
show("float row", lambda: np.asarray([part, 0.5], dtype=np.float64))
show("float row, constant", lambda: np.asarray([np.ma.masked, 0.5], dtype=np.float64))
show("text row", lambda: np.asarray(["0.1", 0.5], dtype=np.float64))

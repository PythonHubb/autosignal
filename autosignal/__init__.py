import pandas as pd

# pyarrow is here for Parquet only: the cleaning's regexes and string sums are written for Python string storage.
pd.set_option("mode.string_storage", "python")

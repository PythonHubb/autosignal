import sys


def show(r):
    print(f"{r.number:>2}  {r.name:<32} {r.rows_in:>9,} -> {r.rows_out:>9,}  changed {r.values_changed:>8,}", flush=True)


def main(argv):
    from . import runner  # here, so the worker processes (they load this file again) start fast
    try:
        if "--import" in argv:
            run_id, added, warning = runner.run_import(on_step=show)
            print(f"import {run_id}: {added:,} complaints added")
            if warning:
                print(warning)
        else:
            print(f"run {runner.run_pipeline(on_step=show)} saved")
    except (runner.PipelineError, runner.NoBaseError) as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

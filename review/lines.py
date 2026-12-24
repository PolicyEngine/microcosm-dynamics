"""The sets of cases 3a to 3d through the whole program, before and now."""
import before, sys
print("##", before.WORD); sys.argv = ["attacks.py", "lines"]
import runpy; runpy.run_path("review/attacks.py" if __import__("os").path.exists("review/attacks.py") else __file__.replace("lines.py", "attacks.py"), run_name="__main__")

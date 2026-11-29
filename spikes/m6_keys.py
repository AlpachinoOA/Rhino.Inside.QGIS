"""M6 spike (V-16): how Rhino treats user-text keys. Headless."""
import importlib.util, os
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rq_m1", os.path.join(HERE, "m1_load.py"))
m1 = importlib.util.module_from_spec(spec); spec.loader.exec_module(m1)
m1.preflight(); m1.load_runtime(); m1.load_rhinocommon(); m1.start_core()
import Rhino
a = Rhino.DocObjects.ObjectAttributes()
a.SetUserString("name", "one"); a.SetUserString("Name", "two")
s = a.GetUserStrings()
print("case:", [(str(k), str(s[k])) for k in s.AllKeys])
a.SetUserString("empty", ""); a.SetUserString(" padded ", " v ")
s = a.GetUserStrings()
print("empty/padded:", [(str(k), str(s[k])) for k in s.AllKeys])
m1.dispose()

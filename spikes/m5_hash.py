"""M5 spike: is the canonical hash stable where serialized bytes are not? (headless)"""
import importlib.util, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
source = open(os.path.join(HERE, "m5_serialize.py"), encoding="utf-8").read()
exec(compile(source.split("results = {}")[0], "m5_serialize", "exec"))  # same fixtures
spec = importlib.util.spec_from_file_location("rq_canonical", os.path.join(HERE, "..", "rhino_inside_qgis", "rhino_adapter", "canonical.py"))
canonical = importlib.util.module_from_spec(spec); spec.loader.exec_module(canonical)

def options():
    o = SerializationOptions(); o.WriteUserData = True; return o

bad = 0
for name, geometry in fixtures().items():
    try:
        h = lambda g: canonical.native_hash(g, 0.001)
        base = h(geometry)
        geometry.SetUserString("gkey", "gval İ")
        back = Rhino.Runtime.CommonObject.FromJSON(geometry.ToJSON(options()))
        in_doc = use_in_document(back)
        second = Rhino.Runtime.CommonObject.FromJSON(in_doc.ToJSON(options()))
        third = use_in_document(second)
        moved = third.Duplicate(); moved.Translate(rg.Vector3d(0.5, 0, 0))
        noise = third.Duplicate(); noise.Translate(rg.Vector3d(1e-9, 0, 0))
        row = {"same": base == h(geometry), "roundtrip": base == h(back), "document": base == h(in_doc),
               "second": base == h(third), "moved_differs": base != h(moved),
               "user_text_kept": third.GetUserString("gkey") == "gval İ", "valid": bool(third.IsValid)}
        failed = [k for k, v in row.items() if not v]
        bad += bool(failed)
        print(name, "OK" if not failed else f"FAIL {failed}", "" if base == h(noise) else "(noise-sensitive)")
    except Exception as error:
        bad += 1
        print(name, "ERROR", f"{type(error).__name__}: {error}"[:300])
print("failures:", bad)
doc.Dispose(); m1.dispose()

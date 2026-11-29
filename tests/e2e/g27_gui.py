"""Keys pressed in the hosted Rhino: do they do what they do in Rhino by itself?

Run through spikes/m1_run_cycles.py with suite g27 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402

WM_KEYDOWN, WM_KEYUP, VK_DELETE = 0x100, 0x101, 0x2E


def press(handle, key):
    """Posted to the window's own queue, so QGIS's message loop delivers it like a real key."""
    user32 = ctypes.windll.user32
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    scan = user32.MapVirtualKeyW(key, 0)
    extended = 1 << 24
    user32.PostMessageW(handle, WM_KEYDOWN, key, 1 | (scan << 16) | extended)
    user32.PostMessageW(handle, WM_KEYUP, key, 1 | (scan << 16) | extended | (3 << 30))


def delete_key_in_a_viewport():
    import Rhino.Geometry as rg

    identity = doc().Objects.AddPoint(rg.Point3d(1, 2, 3))
    doc().Objects.UnselectAll()
    doc().Objects.Select(identity)
    view = doc().Views.ActiveView
    press(view.Handle.ToInt64(), VK_DELETE)
    wait(2.0)
    left = doc().Objects.FindId(identity)
    expect(left is None or left.IsDeleted, "the Delete key did nothing")
    return {"deleted": True}


def with_control(handle, letter):
    state = (ctypes.c_ubyte * 256)()
    ctypes.windll.user32.GetKeyboardState(state)
    state[0x11] = 0x80
    ctypes.windll.user32.SetKeyboardState(state)
    try:
        press(handle, ord(letter))
        wait(2.0)
    finally:
        state[0x11] = 0
        ctypes.windll.user32.SetKeyboardState(state)


def control_shortcuts_in_a_viewport():
    import Rhino.Geometry as rg

    handle = doc().Views.ActiveView.Handle.ToInt64()
    doc().Objects.UnselectAll()
    before = len(objects())
    doc().Objects.AddPoint(rg.Point3d(4, 5, 6))
    with_control(handle, "A")
    chosen = list(doc().Objects.GetSelectedObjects(False, False))
    expect(len(chosen) == before + 1, f"Ctrl+A selected {len(chosen)} of {before + 1}")
    with_control(handle, "C")
    with_control(handle, "V")
    expect(len(objects()) == 2 * (before + 1), f"copy and paste left {len(objects())} objects")
    press(handle, VK_DELETE)
    wait(2.0)
    return {"objects after": len(objects())}


def delete_with_nothing_selected_asks_nothing():
    import Rhino

    doc().Objects.UnselectAll()
    count = len(objects())
    press(doc().Views.ActiveView.Handle.ToInt64(), VK_DELETE)
    wait(1.5)
    expect(len(objects()) == count and not Rhino.Commands.Command.InCommand())


def install():
    install_and_start()


run([install, delete_key_in_a_viewport, control_shortcuts_in_a_viewport, delete_with_nothing_selected_asks_nothing])

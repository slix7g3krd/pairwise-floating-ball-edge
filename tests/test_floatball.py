import pytest
import mobile.floatball as mod

CASES = [
    ("flb_touch_offset", (1,)),
    ("flb_snap_on_release", (1,)),
    ("flb_screen_remap", (1,)),
    ("flb_panel_hide", (1,)),
    ("flb_position_persist", (1,)),
    ("flb_click_threshold", (1,)),
    ("load_floatball", (1,)),
    ("build_floatball", (1,)),
    ("render_floatball", (1,)),
    ("validate_floatball", (1,)),
    ("metrics_floatball", (1,)),
    ("audit_floatball", (1,)),
    ("fallback_floatball", (1,)),
    ("determinism_floatball", (1,)),
    ("replay_floatball", (1,)),
]

@pytest.mark.parametrize("fn_name,args", CASES)
def test_contract(fn_name, args):
    fn = getattr(mod, fn_name)
    assert fn(*args) is not None

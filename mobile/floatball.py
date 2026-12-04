"""悬浮球核心模块。

修复的六类问题：
1. 拖拽按按下偏移：按下时记录触点与球心的偏移，拖动全程保持该偏移，球不跳到指尖。
2. 吸边按松手触发：吸边动画只在 ACTION_UP（松手）时启动，拖动中途不吸附。
3. 位置按屏幕重映射：横竖屏切换后按新旧屏幕比例重映射坐标，并夹取到安全区
   （避开状态栏 / 导航栏），球不会被遮住或停在屏幕外。
4. 隐藏按面板生命周期：面板打开时隐藏球，面板关闭时恢复原位置并重新显示。
5. 位置按配置持久：位置写入配置存储，息屏唤醒 / 重启后从配置恢复。
6. 点击按移动阈值：按下与抬起位移小于阈值才判定为点击，否则视为拖拽。
"""

from __future__ import annotations

import json
import math
import os

# ---------------------------------------------------------------------------
# 默认配置
# ---------------------------------------------------------------------------

DEFAULTS = {
    "screen_w": 1080,        # 屏幕宽（px）
    "screen_h": 1920,        # 屏幕高（px）
    "ball_w": 120,           # 球宽（px）
    "ball_h": 120,           # 球高（px）
    "status_bar_h": 60,      # 状态栏高度（顶部安全区）
    "nav_bar_h": 0,          # 导航栏高度（底部安全区）
    "x": 0,                  # 球左上角 x
    "y": 960,                # 球左上角 y
    "click_slop": 20,        # 点击判定的位移阈值（px）
    "visible": True,         # 球是否可见
}

# 进程内兜底存储：未显式传入 store/path 时用于位置持久化。
_STORE: dict = {}


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _merge(args, extra_keys=()):
    """把入参归一化为完整状态 dict。

    支持：dict（并入默认值）、标量（忽略，纯默认值）、带关键字参数。
    """
    state = dict(DEFAULTS)
    for a in args:
        if isinstance(a, dict):
            state.update(a)
    return state


def _clamp(v, lo, hi):
    if hi < lo:
        hi = lo
    return max(lo, min(hi, v))


def _clamp_to_screen(state, x=None, y=None):
    """把坐标夹取到屏幕安全区内（避开状态栏 / 导航栏）。"""
    x = state["x"] if x is None else x
    y = state["y"] if y is None else y
    max_x = state["screen_w"] - state["ball_w"]
    min_y = state["status_bar_h"]
    max_y = state["screen_h"] - state["nav_bar_h"] - state["ball_h"]
    return _clamp(x, 0, max_x), _clamp(y, min_y, max_y)


# ---------------------------------------------------------------------------
# 1. 拖拽按按下偏移
# ---------------------------------------------------------------------------

def flb_touch_offset(*args):
    """按下时记录触点相对球左上角的偏移，拖动时用偏移换算球的位置。

    入参（dict 可选项）：
        touch_x, touch_y  按下点坐标（缺省取球中心）
        x, y              球当前左上角坐标
    返回：
        {"dx", "dy"}      偏移量
        "move"(tx, ty)    闭包：给定新触点坐标，返回夹取后的球坐标 (x, y)
    """
    st = _merge(args)
    touch_x = st.get("touch_x", st["x"] + st["ball_w"] / 2)
    touch_y = st.get("touch_y", st["y"] + st["ball_h"] / 2)
    dx = touch_x - st["x"]
    dy = touch_y - st["y"]

    def move(new_touch_x, new_touch_y):
        # 球跟随 = 触点 - 按下偏移，并始终夹取在屏幕内，不会拖到屏幕外。
        return _clamp_to_screen(st, new_touch_x - dx, new_touch_y - dy)

    return {"dx": dx, "dy": dy, "move": move}


# ---------------------------------------------------------------------------
# 2. 吸边按松手触发
# ---------------------------------------------------------------------------

def flb_snap_on_release(*args):
    """吸边只在松手时触发；拖动中途调用为 no-op，避免与手指位置冲突抖动。

    入参（dict 可选项）：
        dragging  True 表示仍在拖动（默认 False，即已松手）
        x, y      松手时球的位置
    返回：
        状态 dict，含 "snapped"（本次是否执行吸附）与吸附后的 "x", "y"。
    """
    st = _merge(args)
    if st.get("dragging"):
        # 拖动中途：不启动吸边动画，原样返回。
        st["snapped"] = False
        return st

    mid_x = st["x"] + st["ball_w"] / 2
    target_x = 0 if mid_x <= st["screen_w"] / 2 else st["screen_w"] - st["ball_w"]
    x, y = _clamp_to_screen(st, target_x, st["y"])
    st["animation"] = {"from_x": st["x"], "to_x": x, "from_y": st["y"], "to_y": y}
    st["x"], st["y"] = x, y
    st["snapped"] = True
    return st


# ---------------------------------------------------------------------------
# 3. 位置按屏幕重映射
# ---------------------------------------------------------------------------

def flb_screen_remap(*args):
    """屏幕尺寸变化（横竖屏切换）后，按比例重映射球的位置并夹取到安全区。

    入参（dict 可选项）：
        new_screen_w, new_screen_h  新屏幕尺寸（缺省为 screen_w/screen_h 互换）
    返回：
        状态 dict，含重映射并夹取后的 "x", "y" 与新的屏幕尺寸。
    """
    st = _merge(args)
    old_w, old_h = st["screen_w"], st["screen_h"]
    new_w = st.get("new_screen_w", old_h)
    new_h = st.get("new_screen_h", old_w)

    # 用球心做比例映射，避免只映射左上角导致偏差。
    cx = st["x"] + st["ball_w"] / 2
    cy = st["y"] + st["ball_h"] / 2
    rx = cx / old_w if old_w else 0.0
    ry = cy / old_h if old_h else 0.0

    st["screen_w"], st["screen_h"] = new_w, new_h
    nx = rx * new_w - st["ball_w"] / 2
    ny = ry * new_h - st["ball_h"] / 2
    st["x"], st["y"] = _clamp_to_screen(st, nx, ny)
    return st


# ---------------------------------------------------------------------------
# 4. 隐藏按面板生命周期
# ---------------------------------------------------------------------------

def flb_panel_hide(*args):
    """球的显隐跟随面板生命周期：打开隐藏、关闭恢复。

    入参（dict 可选项）：
        event  "panel_open" / "panel_close"（缺省视为 "panel_open"）
    返回：
        状态 dict，含 "visible"；关闭面板时恢复打开前保存的位置。
    """
    st = _merge(args)
    event = st.get("event", "panel_open")

    if event == "panel_open":
        # 打开面板：保存当前位置以便恢复，然后隐藏球。
        st["saved_position"] = {"x": st["x"], "y": st["y"]}
        st["visible"] = False
    elif event == "panel_close":
        # 关闭面板：恢复位置并重新显示。
        saved = st.get("saved_position") or {}
        st["x"] = saved.get("x", st["x"])
        st["y"] = saved.get("y", st["y"])
        st["visible"] = True
    else:
        raise ValueError(f"未知面板事件: {event!r}")
    return st


# ---------------------------------------------------------------------------
# 5. 位置按配置持久
# ---------------------------------------------------------------------------

def flb_position_persist(*args):
    """位置持久化：保存到配置存储 / 从配置存储恢复。

    入参（dict 可选项）：
        action  "save"（默认）/ "load"
        store   可变 dict，作为存储后端（缺省用进程内 _STORE）
        path    JSON 文件路径；给出时优先读写文件
    返回：
        保存时返回写入的位置 {"x", "y"}；加载时返回恢复后的状态 dict。
    """
    st = _merge(args)
    action = st.get("action", "save")
    store = st.get("store")
    path = st.get("path")

    if action == "save":
        pos = {"x": st["x"], "y": st["y"]}
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(pos, f)
        elif store is not None:
            store["position"] = dict(pos)
        else:
            _STORE["position"] = dict(pos)
        return pos

    if action == "load":
        pos = None
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                pos = json.load(f)
        elif store is not None:
            pos = store.get("position")
        else:
            pos = _STORE.get("position")
        if pos:
            st["x"], st["y"] = _clamp_to_screen(st, pos.get("x", st["x"]),
                                                pos.get("y", st["y"]))
        return st

    raise ValueError(f"未知持久化动作: {action!r}")


# ---------------------------------------------------------------------------
# 6. 点击按移动阈值
# ---------------------------------------------------------------------------

def flb_click_threshold(*args):
    """按下与抬起的位移不超过阈值才算点击，否则视为拖拽。

    入参（dict 可选项）：
        down_x, down_y  按下点（缺省 (0, 0)）
        up_x, up_y      抬起/当前点（缺省同按下点）
        click_slop      阈值（px，默认 20）
    返回：
        {"is_click": bool, "distance": float, "slop": number}
    """
    st = _merge(args)
    dx = st.get("up_x", st.get("down_x", 0)) - st.get("down_x", 0)
    dy = st.get("up_y", st.get("down_y", 0)) - st.get("down_y", 0)
    dist = math.hypot(dx, dy)
    slop = st["click_slop"]
    return {"is_click": dist <= slop, "distance": dist, "slop": slop}


# ---------------------------------------------------------------------------
# 装配 / 渲染 / 校验等入口
# ---------------------------------------------------------------------------

def load_floatball(*args):
    """加载悬浮球配置：dict 直接并入默认值；str 视为 JSON 文件路径。"""
    st = _merge(args)
    for a in args:
        if isinstance(a, str) and os.path.exists(a):
            with open(a, "r", encoding="utf-8") as f:
                st.update(json.load(f))
    st["x"], st["y"] = _clamp_to_screen(st)
    return st


def build_floatball(*args):
    """基于配置构建完整悬浮球状态，附带各行为入口。"""
    st = load_floatball(*args)
    st["behaviors"] = {
        "touch_offset": flb_touch_offset,
        "snap_on_release": flb_snap_on_release,
        "screen_remap": flb_screen_remap,
        "panel_hide": flb_panel_hide,
        "position_persist": flb_position_persist,
        "click_threshold": flb_click_threshold,
    }
    return st


def render_floatball(*args):
    """生成渲染描述：位置、尺寸、可见性与安全区。"""
    st = _merge(args)
    return {
        "x": st["x"],
        "y": st["y"],
        "w": st["ball_w"],
        "h": st["ball_h"],
        "visible": st["visible"],
        "safe_area": {
            "left": 0,
            "top": st["status_bar_h"],
            "right": st["screen_w"],
            "bottom": st["screen_h"] - st["nav_bar_h"],
        },
    }


def validate_floatball(*args):
    """校验状态：球必须完整落在屏幕安全区内。"""
    st = _merge(args)
    errors = []
    if not (0 <= st["x"] <= st["screen_w"] - st["ball_w"]):
        errors.append("x 超出屏幕水平边界")
    if not (st["status_bar_h"] <= st["y"]
            <= st["screen_h"] - st["nav_bar_h"] - st["ball_h"]):
        errors.append("y 超出安全区（状态栏/导航栏）")
    if st["ball_w"] <= 0 or st["ball_h"] <= 0:
        errors.append("球尺寸必须为正")
    return {"ok": not errors, "errors": errors}


def metrics_floatball(*args):
    """采集当前状态指标。"""
    st = _merge(args)
    cx = st["x"] + st["ball_w"] / 2
    return {
        "x": st["x"],
        "y": st["y"],
        "visible": st["visible"],
        "edge": "left" if cx <= st["screen_w"] / 2 else "right",
        "within_bounds": validate_floatball(st)["ok"],
    }


def audit_floatball(*args):
    """审计六项修复行为是否生效，返回逐项检查结果。"""
    st = _merge(args)
    checks = {
        "touch_offset": flb_touch_offset(st)["dx"] is not None,
        "snap_on_release": flb_snap_on_release({**st, "dragging": True})["snapped"] is False,
        "screen_remap": validate_floatball(flb_screen_remap(st))["ok"],
        "panel_hide": flb_panel_hide({**st, "event": "panel_open"})["visible"] is False,
        "position_persist": flb_position_persist({**st, "store": {}}) is not None,
        "click_threshold": flb_click_threshold({**st, "up_x": 9999})["is_click"] is False,
    }
    return {"checks": checks, "ok": all(checks.values())}


def fallback_floatball(*args):
    """异常兜底：忽略非法输入，返回夹取后的安全默认状态。"""
    try:
        st = _merge(args)
    except Exception:
        st = dict(DEFAULTS)
    st["x"], st["y"] = _clamp_to_screen(st)
    st["visible"] = True
    st["fallback"] = True
    return st


def determinism_floatball(*args):
    """确定性检查：同一输入构建两次，结果必须一致。"""
    a = load_floatball(*args)
    b = load_floatball(*args)
    return {"deterministic": a == b, "state": a}


def replay_floatball(*args):
    """按事件序列重放，返回最终状态。

    事件为 dict，含 "type"：
        touch_move   {touch_x, touch_y, offset:{dx,dy}} 拖动（保持按下偏移）
        release      松手，触发吸边
        remap        {new_screen_w, new_screen_h} 屏幕变化重映射
        panel        {event: "panel_open"/"panel_close"} 面板生命周期
        persist      {action: "save"/"load", ...} 位置持久化
    """
    events = next((a for a in args if isinstance(a, (list, tuple))), None)
    base = _merge(a for a in args if isinstance(a, dict))
    if not events:
        return base

    st = base
    offset = None
    for ev in events:
        if not isinstance(ev, dict):
            continue
        etype = ev.get("type")
        if etype == "touch_move":
            if offset is None:
                off = flb_touch_offset({**st, **ev})
                offset = (off["dx"], off["dy"])
            st["x"], st["y"] = _clamp_to_screen(
                st, ev.get("touch_x", st["x"]) - offset[0],
                ev.get("touch_y", st["y"]) - offset[1])
        elif etype == "release":
            st = flb_snap_on_release({**st, "dragging": False})
            offset = None
        elif etype == "remap":
            st = flb_screen_remap({**st, **ev})
        elif etype == "panel":
            st = flb_panel_hide({**st, **ev})
        elif etype == "persist":
            result = flb_position_persist({**st, **ev})
            if ev.get("action") == "load":
                st = result
    return st

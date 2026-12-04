# pairwise-floating-ball-edge

## 领域

应用开发

## 主题

悬浮球拖动与吸边

## 说明

拖拽按按下偏移、吸边按松手触发、位置按屏幕重映射。

## 目录

- `mobile/__init__.py`
- `mobile/floatball.py`：15 个待实现函数，当前全部抛出 `NotImplementedError`
- `tests/test_floatball.py`：15 个参数化用例
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q
```

初始状态：15 个用例全部失败。

# 测试脚本

这些脚本用于验证程序功能，日常使用不需要它们。

## 前提

监看端已在运行。下面命令都在**项目根目录**执行。

## 1. 端到端收流测试

```bash
python viewer.py                       # 先启动监看端（另开一个窗口）
python sharer.py --server 127.0.0.1    # 启动一台采集端

python tests/_test_client.py 127.0.0.1 8080 8
```

输出每台电脑的实际收帧率和带宽，最后打印 `PASS`/`FAIL`。

## 2. 口令与并发测试

```bash
python viewer.py --password test123
python sharer.py --server 127.0.0.1 --password test123

python tests/_test_auth.py
```

验证：错误口令被拒、正确口令放行、4 个观看端同时观看且互不饿死。

## 2b. 鉴权门测试

```bash
python viewer.py --password test123
python sharer.py --server 127.0.0.1 --password test123

python tests/_test_gate.py
```

验证安全边界：未通过口令验证的观看端**收不到任何画面和名册**，
只能收到 `hello`（提示需要口令）和 `auth(need=true)`。

## 3. 断线重连测试

```bash
python tests/_test_reconnect.py
```

自动完成：启动 → 杀掉监看端 → 确认采集端重试 → 重启监看端 → 确认自动恢复。

## 4. 网页界面逻辑测试

```bash
node tests/_ui_test.js
```

用最小 DOM 桩运行 `web/index.html` 里的真实脚本，验证名册渲染、帧配对、
离线标记、宫格列数、口令流程。21 项断言。

## 5. 总验收

```bash
python tests/_final_check.py
```

一键起 1 个监看端 + 3 台采集端（不同分辨率/帧率/色彩），连续收流 10 秒，
逐台核对服务端统计与浏览器实收帧数是否一致。

## 6. 辅助脚本

- `_grab_frames.py`：从实时流里抓取各画面的真实帧，存成 jpg 供人工核对清晰度
- `_make_preview.py`：用真实帧按 `index.html` 的样式合成效果预览图

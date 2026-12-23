# BreakMetrics | 霹雳量化

Breaking 练习视频工作台。第一版支持固定机位托马斯：导入视频 → MediaPipe 提取 → 原画面与 2D 骨架同步回看 → 手动记录起步、接圈。不是打分器。

## 本机运行

需要 Python 3.12、Node.js 22.12+，以及当前 Chrome 或 Edge。下载 [MediaPipe Pose Landmarker Lite 模型](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task)，放入 `models/pose_landmarker_lite.task`。设备运行时不访问模型下载站；模型不随代码分发。

```sh
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
npm run dev
```

打开 `http://127.0.0.1:8765/`，点击“导入视频”。默认只绑定 loopback；不是多人服务。如视频中有路人，框选舞者活动范围并重新分析。标记随片段保存在本机，刷新后可重新定位。

## 架构

- `frontend/`：React + TypeScript + Vite。React 管片段、处理进度和标记；浏览器 `requestVideoFrameCallback` 用实际呈现的帧时间刷新 Canvas。拖动和跳转取目标真实帧区间，不使用平均 FPS 推算。
- `backend/`：Python 本地 HTTP API，单工作线程处理，文件存储，无数据库。PyAV 解码并写无音轨 H.264 播放副本；MediaPipe Pose Landmarker Lite CPU 输出 33 点。浏览前校验播放副本的每一帧时间与姿态表相同。媒体接口支持 HTTP Range。
- `runtime/`：用户视频、播放副本、姿态与标记，Git 忽略。应用不向互联网发送素材。私有数据与模型权重均不纳入发布。

## 边界

首版最多 150 MB 和 3 分钟，优先横屏正面、全身入镜；带旋转元数据的视频需先导出为正常方向。播放副本暂为静音。低置信点不绘制，不自动推断触地。全画面有旁人时不能保证始终锁定同一人，建议使用选区。当前作业不支持自动评分、指标推荐、历史对比；未在 Windows 本机完成端到端验收。

## 回归

```sh
node --test tests/timeline.test.mjs
python -m unittest discover -s tests
```

### 分析接口（预留）

`GET /api/clips/:id/analysis` 在片段就绪后返回 `schemaVersion`、`clipId`、`action`、`rubricVersion` 和两个阶段：`entry`（起步）与 `connection`（接圈）。当前两个阶段均为 `unconfigured`，`score: null`、`suggestions: []`，不生成虚拟结果。以后可返回 `insufficient_data` 或 `ready`；分数采用 `{value,max}`，建议采用 `{id,title,body,evidence:[{frame,label}]}`。证据 `frame` 是当前片段 pose 帧表的零基索引，从该帧表换算真实播放时间；人工标记不视为 AI 证据。评分规则版本必须独立保留。

**当前项目优先级：** 暂停前端迭代，先建立样本驱动、机器可计算的托马斯动作档案，再用标准视频标定参考区间。查看 [托马斯动作档案](standards/flare/README.md) 与 [机器可读 JSON](standards/flare/action-profile.json)。所有参考值和评分参数暂未标定。

历史研究记录（人工评审口径已被替代，不作为自动评分依据）：[托马斯动作评价体系 v0.2](docs/flare-rubric-v0.2.md)。区段证据汇总：运行 python -m research.flare_report POSE_JSON REVIEW_JSON --out REPORT_JSON。评审区间用原片 1 基帧号；旧事件模板使用 0 基，转换时显式 +1。

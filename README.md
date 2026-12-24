# BreakMetrics｜霹雳量化

面向 Breaking 舞者的专业练习视频分析工作台，首个动作：托马斯（Flare）。输入真实练习视频，提取 2D 骨骼，逐帧查看原画面和骨骼、量化关键架子及动作时序，与参考样本比较，输出基于具体证据的训练建议。未来可扩展其他舞蹈动作。

## 当前版本：MVP v0.1.0（2026-12-23）

离线评价流程已完成真实样本试验：9段独立候选视频、119个阶段窗口、251个阶段×指标/坐标的候选观测区间。独立练习素材的两次接圈重复偏差已被发现，并获得用户确认。[实测记录](docs/milestones/mvp-v0.1.0.md) | [参数参考](standards/flare/reference/README.md) | [协作交接与留言](docs/collaboration/HANDOFF.md)

**当前能用**：原视频/2D 骨架同步播放、帧级证据、人工辅助四阶段切分、阶段DTW、关键帧窗口量化和离线参考偏差诊断。**尚未实现**：自动阶段识别、自动计圈可靠性验证、正式总分、自动AI诊断接入和训练历史比较。参考区间是描述性分布，不能当成动作合格线。

## 项目结构

```
BreakMetrics/
├── frontend/                  # React + TypeScript 视频工作台
├── backend/                   # Python 本地 API、MediaPipe Heavy 提取、时间轴
├── standards/
│   └── flare/                 # 托马斯动作档案、指标定义及样本/评价清单格式
│       └── reference/         # 版本化参考参数及脱敏交叉验证摘要
├── research/                  # 离线研究：骨架核验、阶段DTW、窗口试标定、验证、独立诊断
├── docs/
│   ├── milestones/            # 已完成里程碑与实测结果
│   ├── collaboration/         # 跨 Agent 交接、留言、待验证事项
│   └── ...                    # 研究历史文档（非正式评分标准）
├── tests/                     # 可复现的计算、时间轴及契约测试
├── models/                    # 本地模型权重，不提交 Git
└── runtime/                   # 私有原视频、同步副本、骨架、样本清单、测试及证据，不提交 Git
```

参考素材、个人练习视频及逐帧骨架存于授权私有目录或本地 runtime；公共仓库只同步代码、模板、脱敏统计和文档，禁止提交原始视频、个人身份及凭据。

## 本机运行：视频工作台

需要 Python 3.12、Node.js 22.12+ 及 Chrome 或 Edge。模型文件 `models/pose_landmarker_heavy.task` 不随仓库分发：Windows 一键启动脚本会在缺失时默认自动从 [Google 官方地址](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task) 下载并校验 SHA256（`64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b`），校验失败删除文件并报错；已有模型文件也会校验哈希，不符时警告并询问是否重新下载（默认否并停下——参考参数基于统一权重标定，不混用 Lite 或其他权重）。手动启动时请自行下载同一文件放入 `models/` 并核对上述哈希。仅首次获取模型时访问下载站，分析运行时不访问。

**Windows 一键启动**：克隆后双击根目录 `启动.bat`。脚本依次检查 Python/Node（缺失给出下载地址）、检查模型文件（缺失默认自动下载并校验 SHA256，不再询问）、建 `.venv` 并装 Python 依赖、装前端依赖并构建、启动服务并自动打开浏览器 `http://127.0.0.1:8765/`；任一步失败停下并显示原因。保持脚本窗口开着，Ctrl+C 停止。

手动启动（macOS/Linux 或不用脚本时）：

```sh
python -m venv .venv
# Windows: .\.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
npm run dev
```

访问 `http://127.0.0.1:8765/`，导入真实练习视频，可逐帧查看同步骨架并手动标记起步、接圈。有旁人时选框锁定舞者区域；原始时间戳与显示副本逐帧校验。默认仅绑定 loopback；暂不承诺 Windows 本机的端到端验收。视频限制150 MB/3分钟，优先固定正面中低机位、全身入镜，源视频带旋转元数据需先正常导出。

## 离线研究与独立评价

1. **骨骼提取**（模型权重本地，VIDEO主推理及IMAGE独立对照使用同一时间轴）：
   ```sh
   python -m research.extract_heavy_pair runtime/private_input.mp4 --out runtime/experiment
   # 多人背景可使用 --video-roi x0,y0,x1,y1 --image-roi x0,y0,x1,y1 （归一化固定选区）
   ```
2. **补齐阶段证据**：按照 [评价区段清单](standards/flare/evaluation-segments-template.json) 填写原片零基帧号、已人工复核的起步/接圈四方位、镜像方向、固定尺度参考帧及遮挡屏蔽点；保留未闭合圈的可观察阶段，不强行计圈。
3. **独立评价**：
   ```sh
   python -m research.evaluate_keyframe runtime/experiment/video_pose.json runtime/experiment/image_pose.json runtime/experiment/segments.json --out runtime/experiment/evaluation.json
   ```
   输出逐阶段指标值、参考区间、偏差、可用/不可用证据帧，不生成总分。默认读取 `standards/flare/reference/v0.1.0-pilot.json`。
4. **扩充参考库**：按照 [动作档案](standards/flare/README.md)、[样本格式](standards/flare/sample-template.json) 与现有研究工具的命令行说明，登记独立舞者，逐阶段测量、DTW与窗口试算，分组留一验证后再发布新参考统计版本。

## 回归

```sh
python -m unittest discover -s tests
node --test tests/timeline.test.mjs
npm --prefix frontend run build
```

当前 `GET /api/clips/:id/analysis` 仍为未配置占位，保持 score: null 与空建议，不将离线试验虚构为已接通的实时前端功能。下一步优先自动阶段识别和证据质量验证，再接入该接口。历史人工评审口径 [v0.2](docs/flare-rubric-v0.2.md) 已被机器可计算档案替代，仅作历史记录。

## 协作

人及 Agent 均按同一 README、动作契约和 Git 版本记录协作。接手及跨 Agent 意见请查看/追加至 [HANDOFF.md](docs/collaboration/HANDOFF.md)，分工按需要协商而不是写死。合并前核对远端、运行测试及保护私有素材。

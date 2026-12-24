# 自动切分版本实验

保留源码及参数版本，不覆盖原有评分参数、静态参考带及骨骼数据。
- `v01_rebuilt.py`: 12月24日上午重建的KNN+有限状态Viterbi基线，保留原始快照；不是已经丢失的12月23日旧算法的逐字替代。
- `v02_closure.py`: 保留四阶段路径，增加独立的候选完整圈/观测证据判定和退出状态。参数 `parameters/v0.2.json`。
- `v021_closure.py`: 保留v0.2，修复首次起步周期带有准备停顿导致后续正常周期被过度拒绝的问题；自适应圈时长历史只由有证据的接圈周期构成。参数 `parameters/v0.2.1.json`。
- `compare.py`: 用用户授权的私有姿态JSON与训练标注清单执行两版之一：`python -m research.auto_phase.compare --templates PRIVATE_MANIFEST.json --pose PRIVATE_POSE.json --version v0.2.1`。输出原四阶段分段、候选闭合，以及 supported/uncertain/rejected、证据与原因；不输出动作质量评分。

候选闭合进入P_BACK只是循环结构候选，而supported代表当前二维观测支持，不是物理接触真值或高质量动作。未知/遮挡不强行补圈。仅选择旧参考训练模板估计周期下限；所有详细个体数据、视频及骨架保留私有运行目录，不随本仓库公开。新Muse素材首次测试用于发现v0.2的起步污染，v0.2.1同集回归，不再属于独立盲测。

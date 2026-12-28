# 漫画列表与连续阅读的高刷滚动审查

审查基线为 `2440f42`，运行环境为 Windows、Python 3.11.9、PySide6 6.9.3。本文只分析现有实现。**最值得先修的是卡顿后的时间戳、阅读器输入累计误差和重排回跳。** 列表在小数缩放下的整视口重绘也值得优先测耗时。没有证据表明发生了显示器扫描撕裂。

## 先按症状定位

| 看到的现象 | 优先检查 | 证据 |
| --- | --- | --- |
| 两处都在忙完后先挪一点、再跳一大步 | P1 · 待处理信号保留最早时间戳 | 模拟 DWM 节拍复现 |
| 跨屏后速度变了，或帧间距忽大忽小 | P1 · 周期取整有累计误差，回退定时器不随屏幕更新 | 注入时间序列复现取整偏差，混刷待实测 |
| 列表高 DPI 下更容易卡，最后一帧不动 | P1 · 重绘区域放大，P2 · 终点取整 | 离屏统计绘制区域并比较图像 |
| 连续阅读触控板慢拖偏快、偏慢或回不到原处 | P1 · 软件绘制时用取整后位置累加下一次输入 | 离屏复现 |
| 自动滚动时调宽窗口，画面突然向回跳 | P1 · 重排后自动滚动仍沿用旧坐标 | 离屏复现 |
| 画面已翻到下一张，页码没变，或停手后仍甩动 | P2 · 索引更新节流、过期速度样本 | 离屏复现 |
| 自动阅读低速时规律停顿 | 每帧不足一个物理像素，位置重复 | 离屏复现，不能直接计为掉帧 |
| 加载图片时卡顿，图中出现横线或图间有缝 | 检查主线程负载、局部重绘和接缝，再核对呈现 | 代码风险，需实机区分 |

P1 建议先处理，P2 建议随后补回归。离屏测试能观察事件、位置和绘制结果，不能给出真实屏幕帧率、输入到显示延迟或撕裂发生率。下文的 px 默认为逻辑像素，DPR 为设备像素比。

## 1. 哪些操作经过 pacer

| 场景 | 普通滚轮 | 其他操作 |
| --- | --- | --- |
| 漫画列表 | [BaseListWidget](../src/component/list/base_list_widget.py#L82) → [HandleWheelScroll](../src/component/scroll/touch_scroll.py#L285) → [SmoothScrollBar._Advance](../src/component/scroll/smooth_scroll_bar.py#L69) → [ComicItemDelegate.paint](../src/component/list/comic_item_delegate.py#L655) | 非零有效 `pixelDelta` 停止缓动并直接写整数滚动条。触屏走 `QScroller`。 |
| 上下、左右及右左连续阅读 | [ReadNewGraphics.wheelEvent](../src/view/read/read_new_graphics.py#L3514) → [ReadNewScroller.scroll_by / _wheel_tick](../src/view/read/read_new_scroller.py#L69) → [_set_scroll_min_s](../src/view/read/read_new_graphics.py#L2237) | 像素滚动和按住拖动直接改位置。松手惯性、自动滚动各自用 ticker。单页等宽有[独立缓动](../src/view/read/read_new_graphics.py#L1662)，不走连续阅读的全部逻辑。 |

Windows 正常路径为后台线程 `DwmFlush()` 返回 → 记录时间 → 排队向 GUI 线程发信号 → 依次推进订阅者 → Qt 处理绘制 → 窗口合成与显示。**这些阶段没有一一对应关系。** [DwmFlush](https://learn.microsoft.com/en-us/windows/win32/api/dwmapi/nf-dwmapi-dwmflush) 等待此前排队的更新，无法保证返回后才开始计算的画面赶上下一次呈现。[QWidget.update()](https://doc.qt.io/archives/qt-6.9/qwidget.html#update) 允许合并绘制请求。仅凭 ticker 达到 120 次/秒，无法推断显示了 120 张不同的画面。

## 2. 两处共用的时间问题

### 2.1 GUI 忙时保留旧时间，下一次才追赶

[生产和分发](../src/component/scroll/vsync_pacer.py#L127)只允许一个排队中的信号，能防止事件堆积。但 `_pending` 为真时直接跳过，连 `_pendingTickNs` 也没有更新。GUI 恢复时先用旧时间推进，下一次又突然跨过多个周期。若两次更新被合并，用户可能只看到一次大跳。

用假的 `DwmFlush` 和时钟驱动原始 `_Loop`，120 Hz 下依次输入 0、8.33、16.67、25、33.33 ms 的相对时间。在 0 ms 分发一次，第二次拖到 25 ms 的信号产生后才处理，最后处理 33.33 ms。回调得到 **8.33、8.33、25.00 ms**，第二次用的仍是 8.33 ms 的时间戳。首帧固定按一个周期算。[Ticker](../src/component/scroll/vsync_pacer.py#L280) 又将单次步长截到 50 ms，80 ms 的停顿最多只推进 50 ms，能限制跳变，也会让自动滚动少走一段。

建议保留单个通知，锁内持续覆盖为最新采样时间，并记录合并次数。这样可消除多滞后一拍的问题，已经错过的画面仍无法补出。分开定义缓动、惯性和匀速滚动的长暂停策略，并验证停止后重启不会接收上轮积压的旧时间戳。

### 2.2 固定周期吸附可能把持续偏差变成速度误差

[刷新率读取](../src/component/scroll/vsync_pacer.py#L11)使用窗口所在屏幕，失败后取主屏，并限制到 60–480 Hz。[时间步长](../src/component/scroll/vsync_pacer.py#L280)在与最近正整数周期相差不超过四分之一周期时取整，未保留误差。它能抑制小幅随机抖动，但没有检测可变刷新率（VRR）。所有窗口共用一个无目标屏幕参数的等待线程，各自再按屏幕标称频率处理同一时间戳。

固定上一帧时间后，向真实 `_OnVsyncTick` 连续注入 100 个间隔，结果如下。这里模拟的是输入条件，不代表特定显示器实际会产生这些间隔。

| 标称刷新率 | 输入间隔 | 真实累计时间 | 回调累计 dt | 影响 |
| --- | ---: | ---: | ---: | --- |
| 120 Hz | 10.00 ms | 1000 ms | 833.33 ms | 匀速阅读慢约 16.7% |
| 120 Hz | 10.50 ms | 1050 ms | 1050 ms | 刚越过阈值，步长由 8.33 跳到 10.50 ms |
| 144 Hz | 8.33… ms | 833.33 ms | 694.44 ms | 假设实际按 120 Hz 回调，动画进度落后 |

建议以单调时钟累计时间校准，短期平滑保留余差。持续失配时退出周期吸附。分别记录实际采样间隔和窗口所在屏幕，验证混刷、VRR、跨屏及 59.94 Hz。Qt 也明确说明 [QScreen.refreshRate](https://doc.qt.io/archives/qt-6.9/qscreen.html#refreshRate-prop) 只是近似值。

### 2.3 回退和共享分发的边界

- [回退定时器](../src/component/scroll/vsync_pacer.py#L240)用于非 Windows、offscreen 或 DWM 失败。120/144/165/240 Hz 分别取 8/7/6/4 ms，理想频率为 125/142.86/166.67/250 Hz。它用实际经过时间推进，平均速度可接近目标，画面与刷新相位仍会漂移。运行中跨屏不会重设间隔，直到重新启动或回退。[PreciseTimer](https://doc.qt.io/archives/qt-6.9/qtimer.html#accuracy-and-timer-resolution) 也允许晚到，逾期多次只发一次。建议监听屏幕和刷新率变化，并单独记录回退原因。
- [分发循环](../src/component/scroll/vsync_pacer.py#L157)串行执行所有回调，前面的重任务会拖迟后面的滚动。另有低频停摆风险：活对象回调内部的 `RuntimeError` 也会被当作对象已销毁而移除，ticker 仍可能显示 active，后续 `start()` 会直接返回。其他异常可能中断本轮剩余回调。建议区分对象失效与业务异常，逐个隔离、记录并同步活动状态。

## 3. 漫画列表

### 3.1 小数缩放下，局部滚动可能退化为整视口重绘

[滚动条](../src/component/scroll/smooth_scroll_bar.py#L127)将位置拆成整数值和 `subOffset`。偏移变化会请求整视口更新。[列表](../src/component/list/comic_list_widget.py#L163)在偏移非零或滚动量乘 DPR 非整数时也会请求整视口更新。这两处可以合并成一次绘制，但绘制区域仍然很大。这样做能防止搬移旧像素后与新绘制条带错开，直接删掉更新可能重新引入横向错位。

使用 [列表测试窗口](../tests/test_comic_list_scroll_sync.py#L80)，1200×700、40 张无封面卡片，从 0 滚到 120。固定刷新率 120 Hz，逐次调用 `_Advance(1/120)` 并处理事件。在 viewport 过滤 Paint 事件，统计单矩形且覆盖整个视口的次数。每个缩放比例独立启动进程，设置 `QT_SCALE_FACTOR`。

| 缩放 | 推进次数 | 整视口绘制次数 |
| --- | ---: | ---: |
| 100% | 38 | 0 |
| 125% | 41 | 41 |
| 150% | 43 | 40 |
| 175% | 45 | 45 |

这是绘制面积的对比，**45 次整视口绘制不等于掉了 45 帧**。120/144/240 Hz 的整帧时间分别只有 8.33/6.94/4.17 ms，输入、布局和合成都要占用时间。真实封面首次进入视口时，[懒加载队列](../src/component/list/comic_list_widget.py#L100)还会在事件循环中批量提交任务，回调会[创建 QPixmap 或补做圆角](../src/component/list/comic_item_delegate.py#L480)。建议先分冷、热缓存测绘制耗时和区域，再优化卡片缓存与回调批量，保留像素对齐的保护。

### 3.2 起点不同，最后一次推进可能没有可见位移

[收尾分支](../src/component/scroll/smooth_scroll_bar.py#L111)到达整数目标时将偏移清零，[委托](../src/component/list/comic_item_delegate.py#L681)再按卡片坐标取整。175% 下从 2 滚到 122，倒数第二次为 `122 - 0.285714`，最后为 `122`，仅差半个物理像素。对比最后两次 `viewport.grab()` 的物理像素区域 `(0, 50, 1000, 900)`，2→122 和 3→123 的两张图分别完全相同，0→120 则有变化。这是末次取整造成的重复画面，未观察到反向移动。现有[收尾测试](../tests/test_comic_list_scroll_sync.py#L501)从 0 到 120，正好落在物理像素网格上。

建议以最终绘制坐标检验尾段，覆盖不同起点、反向和末端截断。允许不足一个物理像素的最后一步合并，避免为“每帧必动”强行多走一步。

### 3.3 快速反向时仍向原方向滑

[列表](../src/component/scroll/smooth_scroll_bar.py#L171)和[连续阅读](../src/view/read/read_new_scroller.py#L69)均在未完成的目标上累加滚轮输入。当前位置 100、目标 360，再反向输入 120，目标仍为 240，下一次仍向前。这是保留未走完距离的结果，容易被感知成输入延迟。可对比反向时取消剩余距离的手感。两处收尾速度也随 Hz 和 DPR 变化，在 100% 下从 120 Hz 换到 240 Hz，最低速度从 120 增至 240 px/s，因此同一滚轮动作的尾段时长会不同。

## 4. 连续阅读

以下复现使用 `ReadNewGraphics` 软件视口、上下连续模式、600×420 窗口和 8 张预估尺寸 600×900 的占位图。关闭下载、超分、解码调度及外部工具栏回调，保留实际滚动条、布局和索引计算。按测试需要直接推进 ticker 回调，未依赖定时器准点触发。

### 4.1 触控板和拖动用显示位置累计，误差随事件次数放大

[触控板](../src/view/read/read_new_graphics.py#L3575)和[拖动](../src/view/read/read_new_scroller.py#L168)调用 [_scroll_by_s](../src/view/read/read_new_graphics.py#L2354)，每次读回上次已经按物理像素取整的位置，再加本次增量。[软件分支](../src/view/read/read_new_graphics.py#L2259)未保留输入余量。125% 下每次前进 1 px 相当于 1.25 个物理像素，取整后实际只前进 0.8 px，重复 120 次就少走 24 px。

从 0 开始，向 `wheelEvent` 发送竖直 `pixelDelta=-1` 共 120 次，再发送 `+1` 共 120 次。另从 0 单发 `-120` 作对照。

| 缩放 | 单次前进 120 后 | 120 次前进 1 后 | 再反向 120 次后 |
| --- | ---: | ---: | ---: |
| 100% | 120 | 120 | 0 |
| 125% | 120 | 96 | 0 |
| 150% | 120 | 158.67 | 78.67 |
| 175% | 120 | 137.14 | 0 |

150% 经常落在半物理像素处，`floor(x + 0.5)` 两个方向取整不对称，浮点误差也会影响具体数值。建议像滚轮的 `_anim_pos` 一样，单独维护手势累计位置，仅输出到视口时取整。触边、切输入源、尺寸补偿和手势结束时同步基准。验证相同总输入拆成不同包后落点相差不超过一个物理像素。

### 4.2 自动滚动时重排后，下一帧跳回旧坐标

[窗口变宽](../src/view/read/read_new_graphics.py#L3874)会触发 [_relayout_keep_anchor](../src/view/read/read_new_graphics.py#L2398)。它保留自动滚动，重算锚点并写回视口，却未更新 [_auto_pos](../src/view/read/read_new_scroller.py#L278)。在 150% 下设位置为 1600，以 20 px/s 启动自动滚动，将窗口改为 800×420。重排后位置为 **2204.67**，内部仍为 **1600**，下一次 `_auto_tick(1/120)` 后位置回到 **1600**。约 605 px 的回跳来自状态失配，和刷新率无关。

建议重排完成后按最终可用坐标同步自动滚动基准。可参考[图片尺寸修正](../src/view/read/read_new_graphics.py#L3495)时已有的 `on_viewport_shifted`，防止重复补偿。回归要比较重排后与下一次推进之间的位移，不能要求重排前后逻辑坐标相等。

### 4.3 页码可能落后于画面，松手可能沿用旧速度

- [scrollContentsBy](../src/view/read/read_new_graphics.py#L3812)将 [索引、动图和预加载](../src/view/read/read_new_graphics.py#L2748)一起按 16 px 节流。[停止吸附](../src/view/read/read_new_graphics.py#L3679)没有强制刷新索引。150% 下在 892.67 调用 `_load_visible()`，前进 10 px 跨过 897.33 的分界后停下，`current_index()` 为 1，`_cur_idx` 仍为 0。若无其他刷新，依赖 [indexChanged](../src/view/read/read_new_graphics.py#L1431) 的滑块和标签可能停在上一张。建议独立更新轻量可见索引，至少在停止和跨图时刷新，保留重任务节流。
- [速度采样](../src/view/read/read_new_scroller.py#L168)只在移动时淘汰 120 ms 之前的样本。约 50 ms 内拖动 100 px，按住静止 400 ms 再松手，仍启动约 2 px/ms 的惯性。建议松手时按当前时刻重新筛选样本，静止超窗则不启动惯性。

### 4.4 匀速低速滚动的重复位置与加载卡顿要分开看

[默认自动速度](../src/config/setting.py#L216)为 20 px/s。软件模式下按 120 Hz 匀速推进一秒，100% 缩放时 120 次中有 100 次显示位置未变，175% 时有 85 次未变，两者最终都走了 20 px。速度正确，物理像素不足以让每次回调都产生新位置。若强制每次走一个物理像素，100% 下会变成 120 px/s。应按累计距离与间隔均匀性验收。

真正容易挤占帧时间的路径包括以下几处。

- [软件视口](../src/view/read/read_new_graphics.py#L2290)在偏移变化或整数滚动量对应非整数物理像素时请求整视口更新。[OpenGL 视口](../src/view/read/read_new_graphics.py#L339)使用全视口更新，申请 4 倍采样，并通过 [setTransform](../src/view/read/read_new_graphics.py#L2312) 处理小数位置，可能额外触发滚动条计算。两种模式应分别测量。
- 后台解码完成后，[主线程回调](../src/view/read/read_new_graphics.py#L3378)仍会创建位图、[扫描缓存](../src/view/read/read_new_graphics.py#L3000)。[图片长度修正](../src/view/read/read_new_graphics.py#L3471)会移动其后所有图片。[进度环](../src/view/read/read_new_graphics.py#L3116)活跃时每次遍历全部图片，只有屏外任务也可能保持订阅。长章节、连续尺寸回填时建议分别统计这些调用耗时，优先合并布局更新、按可见任务驱动进度环。

## 5. 如何判断撕裂和真实掉帧

| 观察 | 排查方法 |
| --- | --- |
| 细线始终贴着两张图的交界 | 检查[图片接缝覆盖](../src/view/read/read_new_graphics.py#L2511)、图片真实长度和缩放。用带连续斜线的测试图跨页拼接。 |
| 同一张图内部局部错开一行，尤其在 125%–175% | 分别比较正常滚动、强制整视口重绘和 OpenGL。若应用绘制结果里已存在错位，优先查旧像素搬移与[图片绘制偏移](../src/view/read/read_new_graphics_item.py#L415)。注意重新抓图可能触发完整重绘，掩盖残影。 |
| 错位线与图片边界无关，屏幕上下像来自不同时间 | 用高速相机和呈现时间线交叉验证，排除相机滚动快门。普通录屏或一次截图不足以证实或排除扫描撕裂。 |
| 整张画面停一拍再跳，图内没有断层 | 对照输入、tick、paint 和呈现间隔，区分相同位置、更新合并、GUI 堵塞和错过显示周期。 |

### 建议的回归顺序

1. **先回归逻辑。** 固化上述延迟分发、持续周期偏差、分包往返、重排后下一帧、跨图停下和静止松手用例。列表覆盖非零起点，比较最终像素。现有测试可在仓库根目录用 PowerShell 运行。

   ```powershell
   $env:QT_QPA_PLATFORM = 'offscreen'
   $env:PYTHONPATH = 'tests'
   python -B -m unittest test_comic_list_scroll_sync test_read_scroller_vsync test_high_refresh_ui
   ```

   本次用符合 [requirements.txt](../src/requirements.txt) 的系统 Python 执行，**39 项通过**。仓库 `.venv` 为 PySide6 6.5.3 且缺少 cachetools。本文额外复现使用临时探针，未加入测试套件。

2. **再量真实帧时间。** 使用正常 Windows 窗口，关闭 offscreen。按同一时间基准记录输入、DWM 返回、GUI 分发开始/结束、原始与修正 dt、实际绘制起止、绘制区域、意图位置和显示位置。用内存缓冲批量导出，避免逐帧写日志。OpenGL 另记 [frameSwapped](https://doc.qt.io/archives/qt-6.9/qopenglwidget.html#frameSwapped)，它反映顶层窗口合成及交换调用返回，仍不能单独证明扫描时间。结合 PresentMon 或 ETW 核对可归属到目标窗口的呈现事件。
3. **按场景作对照。** 先测 60/120/144/240 Hz 单屏和 100%/150%/175% 缩放，再测混刷跨屏、VRR 和强制定时器回退。列表比较热缓存与新封面批量进入，阅读器比较软件与 OpenGL、静态与加载中、上下与左右及 RTL。每组固定输入轨迹，覆盖缓动收尾、快速反转、慢速自动、拖动松手和调整窗口。
4. **按阶段报告。** 记录 P50/P95/P99 分发延迟、绘制耗时、呈现间隔，统计合并次数、超出 1.5 倍固定刷新周期的呈现间隔、最长停顿和累计位移误差。1.5 倍只是筛查阈值，VRR 要结合实际节拍。只有在意图位置应明显变化且呈现缺失时，才把相应间隔列为疑似掉帧。

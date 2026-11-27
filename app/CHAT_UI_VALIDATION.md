# 小康聊天 UI 修复与验证（2026-11-17）

实际入口为 Android WebView + Vue，Compose 负责宿主与系统 Insets。没有修改后端业务、数据结构或新增 npm/Gradle 依赖。

## 原因与修改

- 原聊天容器有 500px 最小高度、单独减去固定 80px 底栏高度，外壳又用底部 padding 占位。缩小窗口或弹出键盘时，多处高度计算不一致。改为单一视口高度的纵向 flex 布局，main 占剩余空间、聊天列表独立滚动、输入区与底栏自然排列。
- Android 外层处理系统安全区域和 IME；Web 页面通过原生 UA 标记关闭重复 CSS 安全区补偿。普通浏览器保留 CSS 安全区域，通过 visualViewport 响应键盘可视高度变化。
- 对话历史面板原先嵌套在聊天组件内，另用 100dvh；改用 Teleport 放在 body 下，使用独立层级、明确的不透明淡紫背景和遮罩。列表独立滚动，分组、长标题、底部信息有各自边界。关闭、遮罩、Escape 均可收起，焦点返回菜单按钮，背景聊天区域 inert。
- 原 AI 消息直接以文本插值显示 Markdown。改为 Vue VNode 渲染常用标题、粗体、斜体、列表、段落、换行、引用和代码；不执行 HTML，不生成危险协议链接。不承诺完整 CommonMark 扩展（例如表格、复杂嵌套列表）。用户原始消息保持纯文本。
- 原 loadHistory 在 historyLoading 仍为 true、页面还显示加载占位时测量 scrollHeight，导致重进聊天或切换会话停在顶部。现在先退出加载态，再等 DOM 更新并滚到底部。图片加载及视口改变时，仅在跟随最新消息时自动跟随，避免打断用户向上阅读。

未收到用户提及的两张原始截图；无法证明旧版透出背景的确切视觉成因（原 CSS 也声明了不透明背景）。本次验证针对用户描述及代码中的布局风险，已隔离侧栏并检查最终不透明背景。

## 已完成验证

- Vue 类型检查及 Vite production build 通过；存在原有大 JS chunk 警告。
- Android assembleDebug 通过；APK 已覆盖安装到 FamilyHealthPreview，数据保留。
- 本地 Edge 无头浏览器 + 完全拦截 API 的隔离数据回归：320×640、390×780、520×900、768×800、390×360。检查顶栏、列表、输入框、底栏边界、横向溢出、长列表独立滚动、侧栏关闭/遮罩/Escape、成员切换、长 Markdown 与安全转义、模拟发送及滚到底部、切换四个 Tab、重进聊天滚到底部。
- 390×360 仅模拟键盘缩小视口，不等同于真实 Android IME 验证。

## 仍需模拟器/真机手动验证

- 登录后在聊天页真实打开、关闭软键盘，确认输入框始终可见且高度恢复正常；检查不同系统导航方式与刘海屏。
- 真实模型消息发送、实际家庭成员及历史会话切换、图片附件异步加载。自动化发送和数据切换使用隔离模拟响应，没有调用真实模型或写入真实档案。
- 将用户原截图与修复版逐项对照。

## 重跑

`npm run build` 后运行 `node scripts/verify-chat-ui.cjs`。使用已有 Playwright 安装时，将 `PLAYWRIGHT_MODULE` 设为其入口绝对路径；浏览器使用本机 Edge。脚本不新增项目依赖。

截图输出：`.runtime/chat-ui-validation/chat.png`、`drawer.png`。

## 收到原截图后的真实 WebView 复核

用户后续提供的截图确实仍有旧问题。通过 ADB 转发现有 WebView CDP 端点，确认模拟器仍加载旧入口引用的 `index-B0d4qHkR.js`、`index-9pYOEMc3.css`（900 条 CSS 规则），并没有使用上述修复。单纯重启没有清除旧入口缓存。

绕过缓存重新加载后，实际 WebView 加载 `index-B8TMOn7I.js` 和 `index-CFhzBdi7.css`（938 条规则），已确认：

- 侧栏真实背景为不透明 `rgb(248,247,255)`，高度覆盖整个 WebView，列表与底部信息边界清晰。
- 输入区下沿与底栏上沿均为 682.45 CSS px，原大块占位空白消失。
- 实际打开 Android 软键盘，系统 `mInputShown=true`，WebView 从 758.18 缩到 474.18 CSS px；布局更新完成后输入区下沿与底栏上沿均为 398.45 px，输入区可见。关闭键盘后恢复完整高度。
- 真实聊天记录里的粗体已经渲染。

新增持久修复：后端 `/`、`/index.html` 响应 `Cache-Control: no-store, max-age=0`；Android 每次启动使用新的入口查询参数，避免已缓存的旧 HTML 再次被使用，哈希 JS/CSS 仍可缓存。后端已重启并验证新响应头。

真实模拟器截图：`.runtime/chat-ui-validation/android-chat.png`、`android-drawer.png`、`android-keyboard.png`。布局数据同时保存在该目录。

# 家和 · Android（与 Web 共用界面）

> 当前方案已按用户要求调整：Android 主入口使用 WebView 加载同一套 Vue 页面，保持 Web 的布局、颜色、内容和业务流程；Android Studio 打开本目录开发。下文原生 Compose 功能清单是上一版实现记录，已不再作为默认界面。

当前入口为 `WebApp.kt`。网页由同一台 FastAPI 服务的 `dist/` 提供，安卓模拟器使用 `http://10.0.2.2:8000`。浏览器与 App 共用账号、数据及 Vue 源码，设备摘要在 Android 使用独立的 Health Connect 接口。

在 `app` 目录先运行 `npm install`（依赖缺失时），再运行 `build-android.ps1 -Lint`；构建脚本会先校验、构建共享 Vue 页面，再构建 APK。后端使用 `start.ps1` 或已有 `dist` 时使用 `start-backend.ps1`。修改 Web 源码后重新构建网页并刷新 App 即可同步界面。

这台电脑可通过 `app/open-android-studio.ps1` 打开已配置的 Android Studio。SDK 与 `FamilyHealthPreview` 虚拟设备已经配置到同一环境，可在 Device Manager / Running Devices 中管理。安装包缺失文件导致的必需插件错误已通过补齐官方包文件修复，无需重置个人设置。

Android 主机提供系统文件选择与拍照、已登录报告的原生 PDF/图片预览、复诊 PDF 系统保存和 Health Connect 桥接；普通网页继续使用浏览器原有行为。原先的 Compose 页面保留作参考，不作为主导航。

在登录页或「我的 → 设置」打开服务器设置。连接失败时可以核对当前地址、检查连接或恢复模拟器默认地址。安卓返回键可以从校对返回报告详情，再返回病历夹。有未保存的校对内容时，页面会要求选择继续编辑或放弃修改。当前 App 需要连接家和后端，界面资源随该后端部署。

主客户端使用 Kotlin + Jetpack Compose，最低 Android 8.0（API 26）。在 Windows 上用 Android Studio 或 PowerShell 构建 APK，不需要 Mac。现有 iOS 源码保留在 `../ios`，已有账号、档案、报告、计划及数据库继续使用。

## 在这台 Windows 电脑上运行

在 `app` 目录分别执行：

```powershell
# 窗口 1：只启动后端，保留窗口运行
powershell -ExecutionPolicy Bypass -File .\start-backend.ps1

# 窗口 2：构建 APK 并运行客户端单元测试
powershell -ExecutionPolicy Bypass -File .\build-android.ps1
```

APK 输出为 `app/FamilyHealth-debug.apk`，原始构建产物位于 `app/android/app/build/outputs/apk/debug/app-debug.apk`。将 APK 传到安卓手机并允许该来源安装即可，或在启用 USB 调试、只有一台设备连接时运行 `build-android.ps1 -Install`。

本次下载的 Android SDK、Gradle 和依赖缓存都放在 `app/.runtime`，脚本自动优先使用；不会写死这台电脑的用户名或磁盘路径。换电脑时安装 Android Studio、JDK 17、Android SDK Platform 36、Build Tools 35.0.0 与 Platform Tools，打开 `app/android` 等待 Gradle 同步，再选择模拟器或真机点击 Run。命令行可使用随工程附带的 `gradlew.bat`。

当前目录含中文时，优先用 `build-android.ps1`。脚本会临时分配一个空闲盘符给现有目录，提供英文构建路径，避免 JDK 17/Gradle 测试进程误读中文路径；文件不搬动，结束后自动解除映射。`-Lint` 可同时运行 Android 静态检查。Android Studio 的直接运行建议把工程放到英文路径，并配置 SDK；本目录的命令行构建无需改名。

```powershell
cd app/android
.\gradlew.bat :app:assembleDebug :app:testDebugUnitTest :app:lintDebug
```

工程固定使用 AGP 8.10.1、Gradle 8.11.1、Kotlin/Compose 插件 2.1.20、编译 SDK 36、目标 SDK 35。编译 SDK 36 是 Health Connect 1.1.0 的依赖要求，不表示只支持 Android 16 手机。官方工具兼容性见 [AGP 8.10](https://developer.android.com/build/releases/agp-8-10-0-release-notes)。

## 手机连接电脑

模拟器的服务地址填 `http://10.0.2.2:8000`。Android 模拟器通过该地址访问 Windows 的本机后端。

真机与电脑使用同一网络时，先在 `app` 目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-backend.ps1 -LocalNetwork
```

在手机登录页填写电脑的局域网 IP，例如 `http://192.168.1.20:8000`，再登录原账号。本地演示账号 `demo` / `family`，密码均为 `Health2026!`。也可通过 USB 执行 `adb reverse tcp:8000 tcp:8000`，手机填写 `http://127.0.0.1:8000`。仅后者配置后手机的回环地址才会转发到电脑。

调试构建只接受私有网络或本机的 HTTP 服务根地址，Release 仅接受 HTTPS。不会自动修改 Windows 防火墙。服务地址会保存，密码和会话 Cookie 不持久保存；进程结束后重新登录。客户端阻止 HTTP 重定向，报告原件通过当前登录会话读取。

## 功能对应

| 原 iPhone 功能 | Android 实现 |
| --- | --- |
| 登录、底部四入口与成员切换 | Compose + ViewModel，独立内存会话，失效回登录，成员切换丢弃旧响应 |
| 成员与授权 | 建档、编辑、read/write/supervise/export 独立授权与撤销 |
| 健康总览 | 每日设备摘要、医生目标、近期复查、档案入口 |
| 指标与趋势 | 手动输入日期时间、参考范围；指标与条件筛选，按实际时间绘图；未知条件不连接比较 |
| 病历夹 | 系统相机、照片/文件选择，10 MB 限制，搜索、识别状态轮询、回收站与恢复 |
| 原件与校对 | 原生图片/PdfRenderer 分页预览、报告日期/名称修改、逐项编辑与手动补充、版本校验批量确认 |
| 小康对话 | 新建/重命名/历史会话、报告解读、来源附件、待确认记忆 |
| 医生目标与复查 | 创建、编辑、停用目标；复查待办、完成、取消及恢复 |
| 计划与周报 | 逐日打卡、周统计、独立同意发送模型执行资料、下周草稿编辑与确认 |
| 生活建议 | 选报告、核对活动与记忆、可选模型筛选、确认七天计划 |
| 健康记忆 | 分类、搜索、有效期、停用/回收站/恢复、逐条模型许可 |
| 家庭 Lp(a) 对照 | 选择成员及来源记录、核实关系、来源原件、后端提示与参考资料 |
| 复诊 PDF | 日期与内容筛选，系统文件选择器保存及系统分享 |
| Apple HealthKit | 替换为 Health Connect，独立安卓授权与摘要表，旧 iOS 数据保留 |

## Health Connect

设备必须支持 Health Connect；应用会先检测可用性，未安装或不支持时显示说明，报告和手工录入仍可使用。Android 14 起由系统集成，较早系统依设备支持情况安装提供程序；不保证每台国产手机都有该组件。详情见 [官方可用性说明](https://developer.android.com/health-and-fitness/health-connect/availability)。华为/小米等厂商健康平台没有在此版本中直连，需其应用先支持向 Health Connect 写入。

「健康 → 设备与授权」选择项目，明确同意保存，再请求系统权限，点击“立即同步”。仅可连接由当前账号管理且关系为“本人”的档案。没有后台自动读取或写入设备健康数据。

- 步数、活动能量和运动时长按设备当地日历日使用聚合查询，避免自行累加原始步数。官方建议累计项目使用 [aggregate](https://developer.android.com/health-and-fitness/health-connect/read-data)。
- 心率与体重取每日最近一次样本。睡眠只取明确的睡眠阶段，跨午夜裁剪、合并重叠；无分期的卧床时间不当作实际睡眠。
- 每次读取前后核对系统许可；未授权、无记录保留为空，读取错误不提交新快照。同步成功后替换所查窗口，移除旧的空值项目。
- 仅上传最近七天的每日摘要，不上传原始样本；只对导入账号可见，不进入模型、检查指标或复诊 PDF。
- Android 路径 `/members/{id}/android-health`，独立 `android_health_connection` / `android_health_daily` 表。同意版本 `2026-11-17`。iOS 原路径和表保留，许可标识不能跨平台使用。
- 停止同步会删除家和服务器上的安卓摘要，保留设备原始记录。系统读取权限在 Health Connect 设置中撤销。

## 验证与分发

本次的实际验证结果记录在 [VALIDATION.md](VALIDATION.md)。单元测试覆盖服务地址限制、Cookie 隔离、重定向阻断、401、上传上限、零值与睡眠跨段去重。后端在独立临时数据库验证 Android 授权、撤销、家人隔离、快照替换以及跨平台令牌隔离。

```powershell
# 在 app 目录，使用已安装后端依赖的 Python
$env:PYTHONPATH = Join-Path $PWD '.runtime'
python backend/verify_android_health.py
python backend/verify_apple_health.py
python backend/verify_native_contract.py
```

仓库提供 `.github/workflows/android-native.yml`，可在 GitHub Actions 手动构建并下载调试 APK。当前仅准备工作流，不会自动上传仓库或触发云构建。

调试 APK 使用调试签名，适合个人开发和毕业设计演示。Release 不包含个人签名密钥；正式分发时在 Android Studio 生成自己的签名 APK/AAB，并按目标应用商店要求处理目标 SDK、健康权限声明和隐私信息。

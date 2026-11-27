# 安卓迁移验证记录

验证日期：2026-11-17（北京时间），Windows + JDK 17。

## 已执行并通过

| 检查 | 结果 |
| --- | --- |
| `build-android.ps1 -Lint` | `BUILD SUCCESSFUL`，完成原生 Kotlin/Compose 编译、资源打包和 Debug APK 输出 |
| 客户端 `testDebugUnitTest` | 5 项，0 失败，0 错误，0 跳过 |
| `lintDebug` | 0 错误；保留版本更新、KTX 写法及备份配置等非阻断建议，详见构建报告 |
| APK `apksigner verify --verbose --print-certs` | 验证通过，APK v2 签名，Android Debug 证书 |
| `backend/verify_android_health.py` | 7 项通过：同意、本人绑定、范围与日期校验、快照替换、撤销与旧令牌、家人隔离、跨平台许可隔离 |
| `backend/verify_apple_health.py` | 原 Apple 健康接口 6 项回归通过 |
| `backend/verify_native_contract.py` | 完整原生业务流程通过，验证 20 份合成接口响应及复诊 PDF |
| PowerShell/Python 文件检查 | 构建脚本语法解析及新增 Python 模块编译通过 |

后端测试使用独立临时 SQLite 数据库、合成档案和报告，不读取真实业务资料或请求外部模型。原生业务流程覆盖登录、成员、报告上传/原件/批量确认、指标、医生目标、复查、计划与周报、记忆、小康会话、生活建议、家庭对照、健康同步与撤销、权限隔离及 PDF。

当前 APK 为 `cn.jiahe.health`，版本 `0.2.0`，最低 API 26、目标 API 35、编译 API 36。提供的调试签名用于开发安装；没有生成个人正式签名或发布到应用商店。

## 尚未执行

尚未在安卓模拟器或实体安卓手机运行 UI 验收。拍照、文件选择器、PDF 展示、中文软键盘、小屏滚动、断网恢复、系统分享、Health Connect 各项授权/拒绝、真实睡眠样本和不同厂商设备可用性仍需设备验收。界面源码完成与编译通过不等于这些系统交互已经在真机测试。

Health Connect 的本地睡眠去重算法与网络会话行为已通过单元测试；Health Connect 系统服务本身不由这些 JVM 测试模拟。外部模型响应在后端契约检查中使用本地模式，真实模型服务连接也需部署环境确认。

Windows 中文路径首次导致 Gradle 测试进程无法找到工作类。现已通过临时英文盘符别名完成完整构建、测试及 Lint，结束后解除映射；没有搬动项目或修改系统全局环境变量。

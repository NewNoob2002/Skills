# 合并前审查清单

逐项给出 `PASS / FAIL / NOT_RUN / BLOCKED`（不适用于当前 profile 或改动范围的条目可标 `N/A` 并说明理由），FAIL 附 `file:line` 与修正建议。机械门禁结果与人工审查结果分开写。

## A. 所有 profile

- [ ] DOC-001：linux-kernel 导出 API 按 kernel-doc，上游按上游规范；显式 = delete/= default 特殊成员豁免；其余新增自有 C/C++ 函数/方法（含私有/构造/析构/模板/重载）有 Doxygen（`@brief`、逐参数 `@param`、非 void 的 `@return`（构造、析构、转换函数、main 除外）），声明或定义择一，内部函数写在定义前，默认英文或项目指定语言；类级注释不替代；机械检查证明块与标签存在；英文质量、描述准确性、错误/ISR线程上下文/所有权、无重复由评审确认
- [ ] profile 判定有证据；规则冲突按 [profiles.md](../profiles.md) 裁决
- [ ] 硬件事实（寄存器、位、时钟、引脚、DMA、errata）有来源；无来源的标 `UNKNOWN`
- [ ] 所有等待有界，超时时钟在当前启动/休眠阶段有效；tick 回绕处理正确
- [ ] 错误返回值全部检查并传播；外部输入校验长度与范围
- [ ] 无未定义行为：越界、有符号溢出、未初始化、对齐违例、严格别名
- [ ] 共享数据有明确同步；没有用 `volatile` 代替同步
- [ ] 复位、掉电、升级中断时持久状态不损坏
- [ ] 无注释掉的代码；假设写在注释里
- [ ] 未经授权没有 flash/擦除/熔丝/安全配置操作
- [ ] 测试 oracle 来自规格；证据按级别报告
- [ ] 提交未含 Agent 添加的 `Signed-off-by`；生成代码已按项目/上游要求披露

## B. `mcu-baremetal` / `mcu-rtos`

- [ ] `scripts/arch_lint.py` 通过（或违规已列出并说明）
- [ ] `scripts/barrc/check.sh` 通过；`// barr-c:allow` 例外均有理由
- [ ] 编译告警门禁无新增告警（`COMPILER_FLAGS.md`）
- [ ] BARR-C 代码审查类条目：cast 注释（1.6.a）、`static`/`const`（1.8.a/b）、命名前缀（7.1.j–o）、≥ 3 字符变量名（7.1.e）、常量在左（8.6.a）、`else if` 以 `else` 结束（8.2.d）、`break` 对齐（8.3.a）、结构体填充/位序（5.5）
- [ ] ISR：只捕获事件；`_isr` 命名与 `static`；W1C 标志直接写；FreeRTOS 用 `FromISR` / CMSIS-RTOS2 带超时参数 API 超时为 0 / ThreadX 用允许服务且 `TX_NO_WAIT`（`TX-001`）；Cortex-M FreeRTOS 调用 API 的 ISR 优先级按统一移位编码不高于 syscall 阈值且开 `configASSERT`（`ISR-005`）
- [ ] 任务：单一职责、`DelayUntil` 周期（FreeRTOS/CMSIS-RTOS2）、ThreadX 核对优先级反转与抢占阈值（`TX-002`）、栈预算与溢出检测、静态分配
- [ ] RISC-V 目标：无 A 扩展时原子 RMW 改临界区；MMIO/DMA 描述符顺序用 `fence`（`RV-001`）
- [ ] 看门狗基于各子系统进展
- [ ] DMA 缓冲区对齐与 cache 维护（有 D-cache 时）
- [ ] Ceedling（C 模块；C++ 模块见 F 节 CppUTest 条目）：新增/修改的公共函数有测试（正常、参数错误、依赖错误、边界）；`ceedling test:all` 结果与覆盖率已报告
- [ ] map 文件/size：Flash、RAM 余量变化已报告（目标构建可用时）

## C. `zephyr`

- [ ] 100 列、强制花括号、无 `//` 注释、snake_case
- [ ] Coding guidelines：无动态内存、检查返回值、无死代码、无遮蔽、A.1–A.5
- [ ] 硬件来自 devicetree、配置来自 Kconfig；`device_is_ready()` 检查
- [ ] 返回 `int` 负 errno
- [ ] ISR 中只用 ISR 安全 API
- [ ] ztest 用例 + `testcase.yaml`；`west twister -T <dir>` 结果
- [ ] `./scripts/ci/check_compliance.py -c <range>` 结果
- [ ] 提交标题 `area: summary` < 72 字符、正文非空、`Assisted-by:`

## D. `linux-kernel`

- [ ] `checkpatch.pl --strict` 无错误；告警已处理或说明
- [ ] `make W=1` 无新增告警；`make C=1`（sparse）无新增
- [ ] 无 typedef struct、无匈牙利命名、`goto` 清理标签按用途命名
- [ ] 正确使用子系统框架、`dev_err_probe()`、`-EPROBE_DEFER`
- [ ] 寄存器访问用 `readl/writel` 或 regmap；并发用锁/原子/`READ_ONCE`
- [ ] SPDX、GPL-2.0-only 兼容
- [ ] DT binding YAML 通过 `dt_binding_check`；compatible 与驱动一致
- [ ] KUnit/kselftest 结果；未能执行的步骤已说明

## E. `linux-userspace`

- [ ] 系统调用返回值、`EINTR`、部分读写已处理
- [ ] 文件原子写（同目录临时文件 → `fsync` → `rename` → 目录 `fsync`）；资源成对释放
- [ ] GPIO 使用 `libgpiod` 而非已弃用 sysfs（`LNXU-003`）；信号处理仅用 async-signal-safe 函数或 `signalfd`/self-pipe（`LNXU-004`）
- [ ] 非 root、最小权限；需中断级时延或确定性控制环的功能不放在用户态（`LNXU-006`）
- [ ] 单元测试 + sanitizer 结果；host 与目标结果分开

## F. C++（任何 profile 中的 `.cpp/.hpp`）

- [ ] 资源等级已确定，特性使用符合 [cpp/features.md](../cpp/features.md) 决策表
- [ ] `cpp_cost.py check <elf> --tier <Tn>` 通过（T0–T2）；`--allow` 例外有评审理由；如有预算文件，段预算通过
- [ ] 与基线相比的 `cpp_cost.py diff` 增量已报告（T0–T2）
- [ ] 自有 MCU 目标构建使用 `-fno-exceptions -fno-rtti -fno-use-cxa-atexit`（T0–T2），严格告警组 `-Werror`，第三方头 `-isystem`
- [ ] 格式/命名使用所选项目与平台配置；readable-cpp 仅显式自有范围启用，真实编译数据库与工具版本已校验；空范围不回退全仓
- [ ] 全局对象 `constinit`/`constexpr` 构造（T0–T2）；构造函数不访问硬件；硬件在显式 `init()` 中初始化
- [ ] 无 ISR 中首次触达的函数局部静态；无动态初始化的 Meyers 单例（T0）
- [ ] 多态基类为受保护非虚析构 + `final` 实现（T0–T2）；`virtual` 只在运行期选择的边界
- [ ] 无 `std::function`、iostream、异常、RTTI（T0–T2）；标准容器按 [coding.md](../cpp/coding.md) 的内存与容器边界审查：T0 禁止会分配的容器，T1/T2 仅允许池/注入分配器且容量编译期固定、初始化期预留、运行期不扩容，默认 `std::allocator` 禁止
- [ ] Linux 用户态（T3）：异常不穿越 C 边界与 RT 线程；RT 线程启动期预分配并 `mlockall`（`CPP-019`）
- [ ] 原子类型有 `static_assert(is_always_lock_free)`（T0–T2）；ARMv6-M、无 A 扩展 RISC-V 与 64 位用临界区
- [ ] 无 `volatile` 复合运算（C++20）；`volatile` 只用于 MMIO/DMA 描述符
- [ ] ISR 向量 `extern "C"` 且名字与启动文件一致（裸机/RTOS；Zephyr 用 `IRQ_CONNECT`、ESP-IDF 用 `esp_intr_alloc`）；C 回调用 `noexcept` 蹦床；跨边界类型为标准布局
- [ ] SDK 错误码在硬件适配边界（如 `bsp`）映射为 `Status`，返回值 `[[nodiscard]]` 且被检查
- [ ] CppUTest（`mcu-*`、`linux-userspace`；`zephyr` 以 C 节 ztest + Twister 为准、`esp-idf` 以 G 节 IDF Unity 为准，纯逻辑可额外 CppUTest）：新增/修改的公共行为有测试；接缝优先编译期 Fake；`-r2 -s` 运行通过；CppUTest 头最后包含
- [ ] 负向编译测试覆盖关键 `static_assert`（配置校验、Concept 约束，适用时）

## G. `esp-idf`

- [ ] 规范与格式：ESP-IDF Style Guide（4 空格、行宽 120、静态 `s_`、头文件 `#pragma once` + `extern "C"`），`pre-commit run astyle_py`（`ESP-006`）；不混入 BARR-C 格式层
- [ ] SMP 临界区用 `portMUX_TYPE` + `taskENTER_CRITICAL(&mux)` / `taskENTER_CRITICAL_ISR(&mux)`；不用 `taskDISABLE_INTERRUPTS`/`vTaskSuspendAll` 作互斥（`ESP-001`）
- [ ] Flash cache 关闭窗口内须运行的 ISR 用 `ESP_INTR_FLAG_IRAM`，处理链 `IRAM_ATTR`、数据 `DRAM_ATTR`，日志 `ESP_DRAM_LOG*`（`ESP-002`）
- [ ] 任务栈深度按字节计；时序敏感任务显式核亲和性且单核可降级（`ESP-003`）
- [ ] 检查每个 `esp_err_t`：可恢复错误用 `ESP_RETURN_ON_ERROR` 等传播，`ESP_ERROR_CHECK` 不用于发布构建可恢复错误（`ESP-004`）
- [ ] 烧写 eFuse / Secure Boot / Flash Encryption / 禁用下载模式前具备完整型号与明确授权（`ESP-005`）
- [ ] OTA 具备双槽 + `otadata` 与 `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`，自检通过后确认或失败回滚（`ESP-007`）
- [ ] Xtensa 与 RISC-V 双目标兼容与构建（含 `SOC_*`/`CONFIG_IDF_TARGET_*` 隔离），`idf.py size-components` 变化已报告（`ESP-008`）；v6 不用已移除 legacy 驱动且不以关 `-Werror` 代替修告警（`ESP-009`）
- [ ] IDF Unity（`test_apps/`）与 `pytest-embedded` 结果已报告（无开发板标 `NOT_RUN`）

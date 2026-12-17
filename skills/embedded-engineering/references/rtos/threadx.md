# Eclipse ThreadX 要点（与 FreeRTOS 的差异）

ThreadX 现为 Eclipse ThreadX（MIT 许可）。适用 `mcu-rtos`；ISR、任务设计与看门狗的通用规则见 [rtos/mcu-isr-rtos.md](mcu-isr-rtos.md)。API 以目标版本的 ThreadX 用户手册与 `tx_api.h` 为准。

## 1. 与 FreeRTOS 的关键差异（`TX-002`）

| 主题 | ThreadX | FreeRTOS | 移植时的风险 |
| --- | --- | --- | --- |
| 优先级 | 数值越小优先级越高，0 最高 | 数值越大优先级越高 | 直接照搬数值会让优先级完全颠倒 |
| 抢占阈值 | 每个线程有 preemption-threshold，只有优先级高于阈值的线程才能抢占它 | 无对应机制 | 用于减少上下文切换，但会推迟高优先级线程，需要计入时序分析 |
| 启动 | `tx_kernel_enter()` 不返回，在 `tx_application_define()` 中创建对象 | `vTaskStartScheduler()` | 对象创建位置不同 |
| 内存池 | block pool 定长、确定性；byte pool 变长、非确定性 | heap_1…heap_5 | RT 路径只用 block pool |
| 队列消息 | 消息大小以 32 位字为单位，支持 `1..TX_QUEUE_MESSAGE_MAX_SIZE`（默认 16）任意整数个字（`TX_1_ULONG`..`TX_16_ULONG` 为常用宏） | 以字节为单位 | 大消息改为传递指针或索引 |

不要把 FreeRTOS 的 idle task 套到 ThreadX：ThreadX 在无就绪线程时进入调度器的空闲等待路径，并无通用的“固定优先级为 `TX_MAX_PRIORITIES-1` 的 idle 线程”约定。迁移 idle hook 或低功耗逻辑时按目标端口核实（[Cortex-M4/GNU 调度器源码](https://github.com/eclipse-threadx/threadx/blob/master/ports/cortex_m4/gnu/src/tx_thread_schedule.S)）。

优先级映射先检查两侧范围；不能不加条件就套用 `TX_MAX_PRIORITIES - 1 - p`。若使用 `p_tx = N - 1 - p_freertos`，其中 `N = configMAX_PRIORITIES`，须满足 `0 <= p_freertos < N` 且 `TX_MAX_PRIORITIES >= N`；有预留优先级或范围不足时按实际使用的等级重排，并核对定时器线程与抢占阈值（[ThreadX 线程优先级](https://github.com/eclipse-threadx/rtos-docs/blob/main/rtos-docs/threadx/chapter3.md)）。

## 2. ISR 中的服务调用（`TX-001`）

- ISR 中只能调用允许在中断中使用的服务，等待选项必须是 `TX_NO_WAIT`。
- 不得在 ISR 中调用会挂起的服务，例如 `tx_thread_sleep`，或使用非零等待选项的 `tx_queue_receive`、`tx_semaphore_get`。
- ISR 只投递事件（`ISR-001`）：`tx_semaphore_put`、`tx_queue_send(..., TX_NO_WAIT)`、`tx_event_flags_set`。

## 3. 线程与同步

- 线程用静态栈创建：`tx_thread_create(&thread, "name", entry, input, stack, stack_size, priority, preempt_threshold, time_slice, TX_AUTO_START)`，栈数组为静态存储期（`RTOS-003`）。
- 互斥量需要优先级继承时，创建时使用 `TX_INHERIT`。
- 定时器回调默认在系统定时器线程中执行，不在 ISR 中；只有定义 `TX_TIMER_PROCESS_IN_ISR` 时才在 ISR 中执行，此时回调必须遵守 ISR 规则。
- 栈检查：定义 `TX_ENABLE_STACK_CHECKING`，并用 `tx_thread_stack_error_notify` 注册溢出回调；实测余量同样记录到报告中（`RTOS-002`）。

## 4. C++ 与 CMSIS-RTOS2

- C++ 包装规则与 FreeRTOS 相同：线程入口用静态成员蹦床，互斥量包装成 BasicLockable（[cpp/coding.md](../cpp/coding.md) §7）。
- 通过 CMSIS-RTOS2 适配层使用 ThreadX 时，ISR 中的超时同样必须为 0（`ISR-004`），且适配层自身的内存分配策略需要核实。

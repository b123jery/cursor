# Grok Quant Agent v3.1 (Paper)

无人值守 4H 纸面交易循环。默认 **PAPER** 模式，不连接交易所下真实单。

## 当前看板

| 项目 | 值 |
| --- | --- |
| 控制状态 | `RUNNING` |
| 最近周期 | `Day 1 - Cycle 1 (2026-08-14)` |
| 时间 | `2026-08-14T06:24:25Z` |
| 本金 | `100.0` USDT |
| 权益 | `100.0` USDT |
| 峰值权益 | `100.0` USDT |
| 最大回撤 | `0.0%` |
| 胜率 | `0.0` |
| 累计摩擦 | `0` USDT |
| 最近动作 | `EXECUTE_OPEN` `BTCUSDT` |

## 人工控制

编辑 `config/control_signal.json`：

- `RUNNING`：正常扫描与开仓
- `PAUSED`：停止新开仓，继续监控与平仓
- `KILL_SWITCH`：撤销逻辑挂单、市价平掉纸面持仓并停机

或在运行时传入：`python -m src.cycle_runner --command "暂停交易"`。

## 唤醒

```bash
python -m src.cycle_runner
```

建议 cron（UTC 0/4/8/12/16/20）：

```
0 0,4,8,12,16,20 * * * cd /path/to/repo && python -m src.cycle_runner
```

## 目录

- `config/` 控制信号、可演化参数、不可变风控红线
- `src/` 七个决策模块 + 4H 循环入口
- `reports/` 周期快照与全局账本
- `schemas/` JSON Schema

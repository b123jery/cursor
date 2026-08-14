from __future__ import annotations

from typing import Any

from src.models import AccountState
from src.paths import REPORTS_4H_DIR, README_PATH, SUMMARY_PATH
from src.persistence import write_json, write_text
from src.position_monitor import unrealized_pnl


def mark_to_market(state: AccountState, marks: dict[str, float]) -> float:
    return sum(unrealized_pnl(pos, marks.get(pos.symbol, pos.entry_price)) for pos in state.open_positions)


def refresh_account(state: AccountState, marks: dict[str, float], timestamp: str) -> AccountState:
    mtm = mark_to_market(state, marks)
    state.mark_equity(mtm)
    state.updated_at = timestamp
    return state


def write_summary(state: AccountState) -> dict[str, Any]:
    payload = state.to_summary_dict()
    write_json(SUMMARY_PATH, payload)
    return payload


def render_4h_report(cycle: dict[str, Any]) -> str:
    account = cycle["account_snapshot"]
    action = cycle["action_decision"]
    sentiment = cycle["sentiment_engine"]
    lines = [
        f"# 4H Cycle {cycle['execution_cycle']}",
        "",
        f"- timestamp: `{cycle['cycle_timestamp']}`",
        f"- control: **{cycle['control_status']}**",
        f"- equity: `{account['current_equity_usdt']}` / peak `{account['peak_equity_usdt']}`",
        f"- max drawdown: `{account['max_drawdown_pct']}%`",
        f"- regime: **{sentiment['market_regime']}** ({sentiment['macro_score']})",
        f"- action: **{action['action']}** `{action.get('symbol') or '-'}` {action.get('direction') or ''}",
        "",
        "## Exit matrix",
        "",
        f"- structure: {cycle['exit_verification_matrix']['price_structure_status']}",
        f"- momentum: {cycle['exit_verification_matrix']['momentum_status']}",
        f"- vwap: {cycle['exit_verification_matrix']['volume_vwap_status']}",
        f"- reason: {cycle['exit_verification_matrix']['exit_reasoning']}",
        "",
    ]
    return "\n".join(lines)


def write_4h_report(cycle: dict[str, Any]) -> None:
    stamp = cycle["cycle_timestamp"].replace(":", "").replace("-", "")
    path = REPORTS_4H_DIR / f"{stamp}.md"
    write_text(path, render_4h_report(cycle))


def write_readme_dashboard(state: AccountState, cycle: dict[str, Any]) -> None:
    account = cycle["account_snapshot"]
    action = cycle["action_decision"]
    content = f"""# Grok Quant Agent v3.1 (Paper)

无人值守 4H 纸面交易循环。默认 **PAPER** 模式，不连接交易所下真实单。

## 当前看板

| 项目 | 值 |
| --- | --- |
| 控制状态 | `{cycle['control_status']}` |
| 最近周期 | `{cycle['execution_cycle']}` |
| 时间 | `{cycle['cycle_timestamp']}` |
| 本金 | `{account['initial_capital_usdt']}` USDT |
| 权益 | `{account['current_equity_usdt']}` USDT |
| 峰值权益 | `{account['peak_equity_usdt']}` USDT |
| 最大回撤 | `{account['max_drawdown_pct']}%` |
| 胜率 | `{state.to_summary_dict()['win_rate']}` |
| 累计摩擦 | `{state.to_summary_dict()['total_friction_usdt']}` USDT |
| 最近动作 | `{action['action']}` `{action.get('symbol') or ''}` |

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
"""
    write_text(README_PATH, content)

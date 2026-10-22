"""Trần một run theo agent (Spec 036, Spec 170 §13).

Trần chung của một run (env, thiết lập org đã pin) hợp với hội thoại; agent dùng máy tính cần nhiều lượt hơn vì mỗi thao
tác trên trang thường là một lượt model. `budget` của agent trong Template đặt trần riêng (nâng hoặc hạ) tới trần platform;
agent có tool `browser`/`computer` không khai `budget` dùng trần mặc định của máy tính. Cây run nới theo agent rộng nhất
của Template đã pin, để run con dùng máy tính không hết budget cây trước budget của chính nó.
"""
import math

from runtime_config import AgentLimitCeilings

COMPUTER_TOOL_IDS = frozenset({"browser", "computer"})


def uses_computer(config) -> bool:
    return bool(COMPUTER_TOOL_IDS.intersection(getattr(config, "tool_ids", None) or ()))


def default_run_limits(config, steps: int, tokens: int, ceilings: AgentLimitCeilings) -> tuple[int, int]:
    """Trần một run của agent khi Template không khai `budget`: trần chung, hoặc trần máy tính nếu agent có tool máy tính
    (không thấp hơn trần chung)."""
    if uses_computer(config):
        return max(steps, ceilings.computer_steps), max(tokens, ceilings.computer_tokens)
    return steps, tokens


def agent_run_limits(config, steps: int, tokens: int, ceilings: AgentLimitCeilings) -> tuple[int, int]:
    """Trần một run của agent: `budget` của Template (trong trần platform), thiếu trường thì mặc định của agent."""
    default_steps, default_tokens = default_run_limits(config, steps, tokens, ceilings)
    budget = getattr(config, "budget", None)
    if budget is None:
        return default_steps, default_tokens
    return (min(budget.max_model_steps, ceilings.steps) if budget.max_model_steps else default_steps,
            min(budget.max_tokens, ceilings.tokens) if budget.max_tokens else default_tokens)


def widened_tree(agents, *, steps: int, tokens: int, seconds: int, run_steps: int, run_tokens: int, reserve_steps: int,
                 reserve_tokens: int, ceilings: AgentLimitCeilings) -> tuple[int, int, int]:
    """(lượt, token, giây) của cây khi có agent chạy dài hơn trần chung: đủ cho run gốc theo trần chung giao cho agent rộng
    nhất (cộng phần dự trữ); thời gian cây tăng theo cùng tỉ lệ lượt, tối đa trần platform. Không agent nào rộng hơn thì giữ
    nguyên."""
    limits = [agent_run_limits(agent, run_steps, run_tokens, ceilings) for agent in agents]
    top_steps = max((value for value, _ in limits), default=run_steps)
    top_tokens = max((value for _, value in limits), default=run_tokens)
    if top_steps > run_steps:
        steps = max(steps, run_steps + top_steps + reserve_steps)
        seconds = max(seconds, min(ceilings.seconds, math.ceil(seconds * top_steps / run_steps)))
    if top_tokens > run_tokens:
        tokens = max(tokens, run_tokens + top_tokens + reserve_tokens)
    return steps, tokens, seconds

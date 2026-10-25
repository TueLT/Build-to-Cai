"""Bản tiếng Anh của các thông báo platform mà con người đọc (Spec 140 §8e, E2).

Chỉ các key hiện ra cho người dùng: dòng và câu hỏi trong hội thoại, tiêu đề phiếu duyệt, dòng tiến độ, kết quả và lỗi
của run, thông báo trong app. Key chỉ model đọc (chỉ dẫn, sửa output, ngân sách, history) chỉ có bản tiếng Việt trong
`PLATFORM_MESSAGES`: model đọc được cả hai, và chỉ dẫn giữ nguyên cho mọi requester (prompt cache). Mỗi key ở đây phải có
trong `PLATFORM_MESSAGES` với cùng bộ tham số (test `test_platform_messages_en`).
"""

PLATFORM_MESSAGES_EN: dict[str, str] = {
    "effect.applied": "The task was handed over and the recipient was notified.",
    "effect.rejected": "Rejection recorded. The task was not handed over.",
    "effect.not_applied": "The task was not handed over: the proposal didn't meet the conditions; see the details.",
    "effect.no_candidates": (
        "No available member holds the role {role} to take this task. Please say how to proceed (for example, wait "
        "for someone to become available or drop the proposal)."
    ),
    "effect.choose_recipient": "Several available members hold the role {role}: {candidates}. Who should get the task?",
    "investigate.confirm": (
        "This request needs an investigation handed to another agent or person. Do you want to go ahead? Reply "
        "\"yes\" to continue or \"no\" to stop."
    ),
    "investigate.declined": "Stopped as you confirmed: no investigation.",
    "access.question": (
        "Access to {sources} is needed to continue. {granters} Once access is granted, reply here to check again; "
        "replying doesn't grant access by itself."
    ),
    "access.granters": "Members with the role {roles} can grant this access (the organization's access settings).",
    "access.default_granter": "Ask an administrator of your organization to grant this access.",
    "access.label.unknown": "a data source for this task",
    "access.label.corpus": "the document “{title}”",
    "access.label.tool": "the tool “{title}”",
    "access.label.agent": "the agent “{title}”",
    "access.and": " and ",
    "content.withheld": (
        "This content is hidden because it is based on a source you can't read. Ask an administrator of your "
        "organization for read access to that source to see it."
    ),
    "source.title.calculation_on": "Calculation on {inputs}",
    "source.title.calculation": "Calculation",
    "source.title.report": "Report from {agent}",
    "source.title.report_unnamed": "Agent report",
    "source.title.memory": "Agent memory ({path})",
    "request.history_too_long": (
        "This conversation is longer than the model's limit and couldn't be summarized, so the request didn't run. "
        "Start a new conversation or try again later."
    ),
    "human_task.cancelled": "The requester cancelled this task; no result is needed.",
    "human_task.parent_ended": "The run that assigned this task has stopped ({status}); no result is needed.",
    "human_task.not_approved": "The approver didn't agree to assign this task; it was not created.",
    "human_task.reason": "Reason: {reason}",
    "human_task.approval_title": "Assign a task to {assignee}",
    "task_result.done": "{assignee} reported the task «{title}» as done.",
    "task_result.cannot_do": "{assignee} reported they can't do the task «{title}».",
    "step.approval_title": "Approve a step by {agent}",
    "step.approval_question": "Agent {agent} asks for approval before this step: {description}\nReason: {reason}",
    "step.corpus_description": "Search the corpus {corpora} for: {query}",
    "step.corpus_reason": "The Template requires a person to approve searches of this corpus.",
    "step.computer_open_page": "the open page",
    "progress.child_done": "{agent} finished: {summary}.",
    "progress.child_done_bare": "{agent} finished.",
    "progress.child_failed": "{agent} didn't finish its part.",
    "progress.delegate_one": "Assigning {agent}: {objective}",
    "progress.delegate_many": "Assigning in parallel to {agents}.",
    "progress.tools": "Now {tools}.",
    "progress.tool_connector.data": "reading data: {title}",
    "progress.tool_connector.document": "reading a document: {title}",
    "progress.tool_connector.lookup": "looking up: {title}",
    "progress.tool_connector_bare.data": "reading data",
    "progress.tool_connector_bare.document": "reading a document",
    "progress.tool_connector_bare.lookup": "looking up data",
    "progress.tool.metrics_query": "reading metrics {detail}",
    "progress.tool.knowledge_search": "searching documents {detail}",
    "progress.tool.knowledge_read": "reading a document section {detail}",
    "progress.tool.files_list": "listing the conversation's files",
    "progress.tool.files_read": "reading the file {detail}",
    "progress.tool.files_save": "saving the file {detail} to the conversation",
    "progress.tool.artifact_render": "building the artifact {detail}",
    "progress.tool.sandbox_run": "running code in the sandbox",
    "progress.tool.skill_load": "reading the skill {detail}",
    "progress.tool.memory": "using memory {detail}",
    "progress.tool.calendar_find_free_slots": "finding free meeting times",
    "progress.tool.template_request_change": "sending a Template change request",
    "progress.tool.routine_list": "viewing routines",
    "progress.tool.notify": "notifying the requester",
    "progress.tool.ticket_create": "creating the ticket {detail}",
    "progress.tool.ticket_list": "viewing tickets",
    "progress.tool.ticket_read": "reading the ticket {detail}",
    "progress.tool.ticket_comment": "commenting on the ticket {detail}",
    "progress.tool.ticket_update_status": "changing the status of the ticket {detail}",
    "progress.tool.template_read": "reading the Template {detail}",
    "progress.tool.trace_read": "reading the trace {detail}",
    "progress.tool.admin_overview": "viewing the admin overview",
    "progress.tool.run_list": "viewing runs {detail}",
    "progress.tool.approval_list": "viewing approvals {detail}",
    "progress.tool.connector_status": "checking MCP connections",
    "progress.tool.audit_search": "searching the audit log {detail}",
    "progress.tool_skill_requested": "using the skill {detail} (as asked)",
    # Spec 171–172: máy tính của agent (dòng tiến độ và thẻ duyệt người đọc).
    "progress.tool.browser": "using the browser: {detail}",
    "progress.tool.computer": "using the computer: {detail}",
    "progress.computer.navigate": "opening {host}",
    "progress.computer.read": "reading the page",
    "progress.computer.look": "looking at the screen",
    "progress.computer.click": "clicking",
    "progress.computer.type": "typing",
    "progress.computer.key": "pressing a key",
    "progress.computer.scroll": "scrolling",
    "progress.computer.wait": "waiting for the page to load",
    "progress.computer.tabs": "switching tabs",
    "progress.computer.upload": "uploading a file",
    "progress.computer.sign_in": "asking you to sign in",
    "progress.computer.handoff": "asking you to do a step",
    "progress.computer.files": "copying files",
    "progress.computer.other": "working on the page",
    "step.computer_action": "{description} on {domain}",
    "step.computer_action_bare": "{description}",
    "step.computer_sign_in": "Sign in to {site} in the agent's browser",
    "step.computer_handoff": "Do a step on the agent's computer: {reason}",
    "step.computer_reason.sign_in": (
        "The agent never sees or types the password; sign in yourself, then select “Done, continue”."),
    "step.computer_reason.handoff": (
        "The agent may not do this step itself ({kind}); do it, then select “Done, continue”, or “Skip”."),
    "plan.approval_title": "Plan by {agent}: {title}",
    "plan.question": "{agent} proposes a plan: {title}",
    "plan.question_revision": "{agent} proposes a change to the approved plan (version {revision}): {title}",
    "plan.question_rework": (
        "{agent} reworked the plan as asked for version {revision_of} (version {revision}): {title}"
    ),
    "plan.question_scope": "Scope: {scope}",
    "plan.question_step": "{number}. {title} — {agent}",
    "plan.question_assumptions": "Assumptions: {items}",
    "plan.question_open": "Open questions: {items}",
    "plan.question_hint": "Approve, edit or ask for a new plan before the agent starts.",
    "plan.self": "does it itself",
    "plan.rejected": "The approver rejected the plan, so the request stopped; no tasks were assigned.",
    "plan.not_approved": (
        "The plan wasn't approved after {count} reworks, so the request stopped; no tasks were assigned."
    ),
    "run.loop_budget_exceeded": "The run went over its limit of {limit} model/tool calls and stopped to avoid a loop.",
    "run.tree_budget_exceeded": (
        "The run tree (the main run and every run it assigned) used all {limit} model calls; the whole tree stopped."
    ),
    "budget.reason.run_steps": "the run used all its allowed model calls",
    "budget.reason.tree_steps": "the request used all its allowed model calls",
    "budget.reason.run_tokens": "the run used almost all its allowed tokens",
    "budget.reason.tree_tokens": "the request used almost all its allowed tokens",
    "budget.reason.tree_time": "the request used almost all its allowed running time",
    "budget.reason.repeated_tool_error": "the agent repeated a failing tool call",
    "budget.reason.model_output_invalid": "the model's output was still invalid after a retry",
    "budget.reason.provider_unavailable": "the model service is temporarily not responding",
    "budget.reason.stopped_by_user": "the requester pressed Stop for this part",
    "budget.partial_limitation": "Stopped early because {reason}; this is a partial result.",
    "capability.missing_limitation": "The agent doesn't have: {missing}",
    "provider.partial_limitation": "The model service is temporarily not responding; this is a partial result.",
    "provider.unavailable": (
        "The model service didn't respond after several tries; there is no result yet. Please send the request again."
    ),
    "budget.platform_summary": (
        "Stopped early because {reason}; partial result put together by the platform (the agent had no time to write "
        "its own)."
    ),
    "budget.platform_child": "Result from {agent}: {summary}",
    "budget.platform_tools": "{count} tool or source results so far in this part (see the attached sources).",
    "budget.unverified_removed": "Removed claims pointing to sources that aren't in the result: {details}",
    "run.child_crashed": (
        "This part stopped because of an internal platform error; any results it already had are still attached."
    ),
    "request.partial_after_failures": (
        "The request kept failing after {attempts} tries and stopped early; partial result put together by the "
        "platform from the parts that finished."
    ),
    "request.partial_unfinished": "Not finished: {agent}.",
    "run.graph_version_retired": (
        "This run uses a retired version of the platform and can't continue. Please send the request again."
    ),
    "approval.expired": (
        "The approval request expired, so the request stopped; the action or step wasn't carried out. You can send "
        "the request again if you still need it."
    ),
    "request.cancelled_waiting": (
        "The request was cancelled while waiting for someone; unfinished work and pending approvals weren't carried out."
    ),
    "trace.task_message": "Message to @{agent}: {text}",
    "join.sent": "→ Sent to #{number} {title}",
    "debate.end.consensus": "the sides reached consensus",
    "debate.end.max_rounds": "all rounds were used",
    "debate.end.tree_budget": "the run tree used all its model calls",
    "debate.end.run_budget": "the moderator's run used all its model calls",
    "debate.end.participants_failed": "no side finished the round",
    "debate.limit.tree_budget": (
        "The debate stopped after {rounds} rounds because the run tree used all its model calls "
        "(CAI_RUN_TREE_MAX_MODEL_STEPS); the summary is based only on what was said so far."
    ),
    "debate.limit.run_budget": (
        "The debate stopped after {rounds} rounds because the moderator's run used all its model calls "
        "(CAI_RUN_MAX_MODEL_STEPS); the summary is based only on what was said so far."
    ),
    "debate.limit.participants_failed": "No side finished round {round}; the debate stopped with what it had.",
    "debate.limit.no_summary": (
        "The moderator couldn't write a valid summary; the platform lists each side's last argument."
    ),
    "debate.summary.title": "Debate summary: {question}",
    "debate.summary.agreed": "Points of agreement:",
    "debate.summary.disputed": "Points still disputed:",
    "debate.summary.position": "  - {participant}: {position}",
    "debate.summary.recommendation": "Recommendation: {text}",
    "debate.summary.conclusion": "Moderator's conclusion: {text}",
    "debate.summary.limitation": "Limitation: {text}",
    "debate.summary.last_arguments": "Each side's last argument",
    "debate.judge_question": (
        "The debate ended after {rounds} rounds ({reason}). Your call: pick one side's argument, give a different "
        "conclusion, or ask for one more round (only below {max_rounds} rounds)."
    ),
    "debate.more_round_refused": (
        "The debate already ran all {max_rounds} rounds, so no more rounds can be added. Pick a side or give a "
        "different conclusion."
    ),
    "debate.judgment_invalid": (
        "That choice isn't valid. Pick one participant's argument, give a different conclusion (with text) or ask for "
        "one more round."
    ),
    "request.usage_cap_reached": (
        "Your organization has used all of this month's free usage, so the request didn't run. The allowance renews "
        "on the 1st of next month; an administrator can add your own API key in Settings › Model providers to "
        "continue now."
    ),
    "run.usage_cap_reached": (
        "Your organization has used all of this month's usage (including the margin for running work), so the agent "
        "stopped at this step. An administrator can add your own API key in Settings › Model providers to continue."
    ),
    "usage.cap_warning": "Your organization has used {percent}% of this month's usage (${spent} / ${cap}).",
    "usage.cap_reached": (
        "Your organization has used all of this month's usage (${cap}). New requests are paused until the 1st of next "
        "month or until your own API key is added."
    ),
    "request.attempts_exhausted": (
        "The request couldn't be processed after {attempts} tries and stopped. You can send it again; if it keeps "
        "failing, tell an administrator."
    ),
    "org.export_ready": "Your organization's data export is ready. Download it in Settings › Data within {days} days.",
    "org.export_failed": "The organization's data export couldn't be created. Try again; if it keeps failing, contact support.",
    "org.deletion_scheduled": (
        "Your organization will be permanently deleted on {date}, with every space, conversation and file. Save the "
        "data you need before then. An administrator can cancel the deletion in Settings › Data."
    ),
    "org.deletion_cancelled": "The organization's deletion was cancelled. The organization and its data are kept.",
    "computer.describe.open": "open {url}",
    "computer.describe.upload": "upload {files}",
    "computer.describe.key": "press {keys}",
    "computer.describe.key_in": "press {keys} in {target}",
    "computer.describe.type": "type into {target}",
    "computer.describe.type_focused": "type into the selected field",
    "computer.describe.dialog": "accept the page's dialog",
    "computer.describe.click": "click {target}",
    "computer.describe.other": "{member} on the page",
    "computer.detail.device_site": "site not yet allowed on the user's computer",
    "computer.detail.domain_ask": "site that needs approval when the agent uses it",
    "computer.detail.file_upload": "sends a file to the page",
    "computer.detail.form_submit": "button that submits a form",
    "computer.detail.verb": "the word “{verb}”",
    "computer.detail.enter_submit": "Enter submits a form",
    "computer.detail.enter_composer": "Enter may send (button “{verb}”)",
    "computer.detail.dialog_confirm": "accepts the dialog “{message}”",
    "computer.detail.safety_check": "the model's safety check: {detail}",
    "computer.detail.password_field": "password field: the user signs in",
    "computer.detail.payment_field": "payment card field: the user types it",
    "computer.detail.one_time_code_field": "verification code: the user types it",
    "computer.detail.captcha": "CAPTCHA that a person must solve",
}

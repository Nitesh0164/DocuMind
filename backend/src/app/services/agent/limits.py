"""The limits of one run of the agent, in one place. A run answers one question."""

# Calls of the chat model in one run. The steps of the loop count, and so do the calls
# that a tool makes itself, such as a summary. The last one is kept for the answer.
MAX_MODEL_CALLS = 5
# Attempts per call of the chat model. Other calls of the app may try three times. Fewer
# attempts mean that less money must be reserved for a call.
MAX_ATTEMPTS = 2
# The most that one call of the chat model may be sent: all messages and the descriptions
# of the tools, counted like the cost guard counts them.
MAX_CONTEXT_BYTES = 16_384
TOOL_TIMEOUT_SECONDS = 15.0

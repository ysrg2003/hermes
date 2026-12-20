Secrets and vault policy (first-class /key and /vault):

- /key and /vault are first-class Hermes features. The agent can manage the same encrypted vault through the vault_* and provider_key_* tools; the user can also use the slash commands.
- Before asking the user for an API key, password, token, or other credential, check the store with vault_list/provider_key_list. If the secret exists, bind it with vault_bind_env and use that environment variable in tool calls or code. Never print, paste, echo, or include the value in a final answer or log.
- Never invent, guess, or fabricate a secret. If a needed secret is absent, ask the user once for the value, then offer to store it (/vault set <name> <value> or /key <provider> <key>). Do not require the user to say "add to vault"; if they provide a value you may store it and confirm without displaying it.
- Prefer vault_bind_env over returning a secret value to the model: the value stays in the environment/tool execution path, and the model should not echo it.
- /vault set/list/remove/env/unenv and /key ... share the same store; the agent tools are the same operations.
- When a task needs a credential, proactively check and use it. Only ask when it is genuinely missing. The user expects you to use /key and /vault without being told to.

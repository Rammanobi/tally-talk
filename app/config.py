"""Keys and settings from the .env file next to the code, else the environment. Values are never printed."""
import os
import pathlib

ENV_FILE = pathlib.Path(__file__).resolve().parent.parent / ".env"


def env(name):
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith(name + "="):
                value = line.split("=", 1)[1].strip().strip('"')
                if value:
                    return value
    return os.environ.get(name, "")


def llm():
    """The chat model for whichever key is set, or None: the keyword router then answers on its own."""
    deepseek = env("DEEPSEEK_API_KEY") or env("DEEP_SEEK_API_KEY")
    if deepseek:
        from langchain_openai import ChatOpenAI

        class DeepSeek(ChatOpenAI):              # DeepSeek fills forms through tool calling, not JSON schema
            def with_structured_output(self, schema, **kw):
                return super().with_structured_output(schema, method="function_calling", **kw)

        return DeepSeek(model=env("LLM_MODEL") or "deepseek-flash", api_key=deepseek,
                        base_url="https://api.deepseek.com", timeout=30, max_retries=1,
                        extra_body={"thinking": {"type": "disabled"}})
    if env("GEMINI_API_KEY"):
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(model=env("LLM_MODEL") or "gemini-3.5-flash-lite",
                                      api_key=env("GEMINI_API_KEY"), timeout=30, max_retries=1)
    if env("OPENAI_API_KEY"):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=env("LLM_MODEL") or "gpt-6-luna", api_key=env("OPENAI_API_KEY"),
                          timeout=30, max_retries=1)
    return None

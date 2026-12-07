# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=1.40", "python-dotenv>=1.0"]
# ///
"""连通性测试：确认对话和 Embedding 两个接口都通。
用法：在仓库根目录准备好 .env（参考 .env.example），然后运行  uv run scripts/smoke_test.py
"""
import os
import time

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
key = os.environ["VLLM_API_KEY"]
llm = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=key)
emb = OpenAI(base_url=os.environ["EMB_BASE_URL"], api_key=key)

print("== 1. 对话接口 ==")
t0 = time.time()
r = llm.chat.completions.create(
    model=os.getenv("LLM_MODEL", "qwen3"),
    messages=[{"role": "user", "content": "有給休暇は入社後いつから取得できますか？一文で答えてください。"}],
    max_tokens=200,
    temperature=0.2,
    extra_body={"chat_template_kwargs": {"enable_thinking": False}},  # 关闭 Qwen3 的思考模式，回答更快
)
print(r.choices[0].message.content)
print(f"耗时 {time.time() - t0:.1f}s, tokens: {r.usage}")

print("\n== 2. Embedding 接口 ==")
e = emb.embeddings.create(model=os.getenv("EMB_MODEL", "bge-m3"), input=["就業規則", "有給休暇の付与日数"])
print(f"向量条数 {len(e.data)}, 维度 {len(e.data[0].embedding)}")  # bge-m3 应为 1024

print("\n全部通过 ✅")

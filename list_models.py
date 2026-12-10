from openai import OpenAI
from app.config import Settings

s = Settings()
print("configured model:", repr(s.llm_model))
client = OpenAI(api_key=s.openai_api_key, base_url=s.openai_base_url)
for m in client.models.list():
    print(m.id)
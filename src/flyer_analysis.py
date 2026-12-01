from google import genai
from openai import OpenAI
import base64, io, os
from PIL import Image

def google_analysis(API_KEY, model, contents, pydantic_model):
    with genai.Client(api_key = API_KEY) as client:
        response = client.models.generate_content(
                                    model=model.id,
                                    contents=contents,
                                    config={'response_mime_type':"application/json",
                                            "response_schema": pydantic_model.model_json_schema()}
                                    )
        return response.text


def pil_to_data_url(img: Image.Image, fmt="JPEG") -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format=fmt)
    return f"data:image/{fmt.lower()};base64,{base64.b64encode(buf.getvalue()).decode()}"

def gemini_contents_to_messages(contents) -> list[dict]:
    parts = []
    def add(item):
        if isinstance(item, (list, tuple)):
            for sub in item:
                add(sub)
        elif isinstance(item, Image.Image):
            parts.append({"type": "image_url", "image_url": {"url": pil_to_data_url(item)}})
        elif isinstance(item, str):
            parts.append({"type": "text", "text": item})
        else:
            raise TypeError(f"Unsupported content type: {type(item)}")
    add(contents)
    return [{"role": "user", "content": parts}]


def openAI_analysis(API_KEY, model, contents, pydantic_model, base_url=None):
    # Endpoint and key come from the environment (CI secrets LLM_BASE_URL /
    # LLM_API_KEY), e.g. LLM_BASE_URL=http://llm.lan.fuhr.no:8080/v1
    base_url = base_url or os.environ.get("LLM_BASE_URL")
    if not base_url:
        raise RuntimeError("LLM_BASE_URL is not set (e.g. http://llm.lan.fuhr.no:8080/v1)")
    api_key = os.environ.get("LLM_API_KEY") or API_KEY or "none"
    messages=gemini_contents_to_messages(contents)
    # timeout: the SDK default is 10 min, which cut off long thinking runs.
    # max_retries=0: the SDK would otherwise silently retry twice; the retry
    # loop in Gemini_Parser handles retries and logs them.
    with OpenAI(base_url=base_url, api_key=api_key, timeout=1200, max_retries=0) as client:
        response = client.chat.completions.create(
            model=model.id,
            messages=messages,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": pydantic_model.__name__,
                    "schema": pydantic_model.model_json_schema(),
                },
            },
        )
        print(response.choices)
        print(response.usage)
        return response.choices[0].message.content
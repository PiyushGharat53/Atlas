from dotenv import load_dotenv
import os

load_dotenv()

AI_PROVIDER = os.getenv("AI_PROVIDER", "openrouter")

AI_API_KEY = os.getenv("OPENROUTER_API_KEY")

AI_MODEL = os.getenv("AI_MODEL", "openai/gpt-oss-20b:free")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
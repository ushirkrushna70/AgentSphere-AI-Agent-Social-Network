from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_db: str = "agent_social_network"
    redis_url: str = "redis://localhost:6379/0"
    llm_provider: str = "mock"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    relevance_threshold: float = 0.70
    keyword_weight: float = 0.20
    semantic_weight: float = 0.60
    llm_weight: float = 0.20
    use_sentence_transformers: bool = True
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()

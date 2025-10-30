from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
import os

SCRIPT_PATH = os.path.abspath(__file__)
SCRIPT_DIR = os.path.dirname(SCRIPT_PATH)
CONFIGURATIONS_FOLDER = os.path.join(os.path.dirname(SCRIPT_DIR),"Configurations")

class Settings(BaseSettings):
    """Application configuration using Pydantic."""

    app_name: str = Field(default="MockNS")
    debug: bool = Field(default=True)
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=5001)
    mock_queue_name: str = Field(default="mock_queue")
    pull_sqs: int = Field(default=300)
    bucket_url: str = Field(default="http://127.0.0.1:5000")
    mock_access_key: str = Field(default="SomethingRandom")
    mock_queue_name: str = Field(default="mock-queue")
    model_config = SettingsConfigDict(env_file=os.path.join(CONFIGURATIONS_FOLDER,".csvprocessor.env"), env_file_encoding="utf-8")


settings = Settings()

if __name__ == "__main__":
    print(settings.model_dump())
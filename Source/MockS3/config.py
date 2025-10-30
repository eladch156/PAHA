from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
import os

SCRIPT_PATH = os.path.abspath(__file__)
SCRIPT_DIR = os.path.dirname(SCRIPT_PATH)
CONFIGURATIONS_FOLDER = os.path.join(os.path.dirname(SCRIPT_DIR),"Configurations")

class Settings(BaseSettings):
    """Application configuration using Pydantic."""

    app_name: str = Field(default="MockS3")
    debug: bool = Field(default=True)
    host: str = Field(default="127.0.0.1")
    unified_name_manager_url: str = Field("http://127.0.0.1:5001")
    port: int = Field(default=5000)
    data_dir: Path = Field(default=Path("data"))
    region: str = Field(default="eu-east-1")
    mock_access_key: str = Field(default="SomethingRandom")
    mock_secret_key: str = Field(default="SomethingRandom")
    mock_queue_name: str = Field(default="mock-queue")

    model_config = SettingsConfigDict(env_file=os.path.join(CONFIGURATIONS_FOLDER,".mockS3.env"), env_file_encoding="utf-8")


settings = Settings()

# Ensure data directory exists
settings.data_dir.mkdir(exist_ok=True)

if __name__ == "__main__":
    _logger.debug(settings.model_dump())
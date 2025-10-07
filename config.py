import os
from dotenv import load_dotenv
load_dotenv()

class Settings:
    MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
    DATABASE_NAME = os.getenv("DATABASE_NAME", "codethon")
    SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key-here")
    SESSION_EXPIRE_MINUTES = int(os.getenv("SESSION_EXPIRE_MINUTES", 30))

settings = Settings()

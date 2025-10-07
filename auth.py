from fastapi import Request, Form, status
from fastapi.responses import RedirectResponse
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure
from config import settings
import uuid
from datetime import datetime, timedelta

# Connect Mongo
try:
    client = MongoClient(settings.MONGODB_URL)
    db = client[settings.DATABASE_NAME]
    users_collection = db["users"]
    print("Connected to MongoDB successfully")
except ConnectionFailure:
    print("Failed to connect to MongoDB")

sessions = {}

class AuthHandler:
    def __init__(self):
        self.users_collection = users_collection
        self.sessions = sessions

    async def login_user(self, request: Request, email: str, password: str):
        # Admin fast-path
        if email == "admin@gmail.com" and password == "admin":
            session_id = str(uuid.uuid4())
            session_data = {
                "email": email,
                "user_id": "admin",
                "username": "Admin",
                "created_at": datetime.now(),
                "expires_at": datetime.now() + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES)
            }
            self.sessions[session_id] = session_data
            resp = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
            resp.set_cookie(key="sessionid", value=session_id)
            return resp

        user = self.users_collection.find_one({"email": email, "password": password})
        if user:
            session_id = str(uuid.uuid4())
            session_data = {
                "email": email,
                "user_id": str(user["_id"]),
                "username": user["username"],
                "created_at": datetime.now(),
                "expires_at": datetime.now() + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES)
            }
            self.sessions[session_id] = session_data
            resp = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
            resp.set_cookie(key="sessionid", value=session_id)
            return resp
        else:
            from main import templates
            return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid email or password"})

    async def register_user(self, request: Request, username: str, email: str, password: str):
        existing_user = self.users_collection.find_one({"email": email})
        if existing_user:
            from main import templates
            return templates.TemplateResponse("login.html", {"request": request, "error": "User with this email already exists"})
        user_data = {"username": username, "email": email, "password": password, "created_at": datetime.now()}
        result = self.users_collection.insert_one(user_data)

        session_id = str(uuid.uuid4())
        session_data = {
            "email": email,
            "user_id": str(result.inserted_id),
            "username": username,
            "created_at": datetime.now(),
            "expires_at": datetime.now() + timedelta(minutes=settings.SESSION_EXPIRE_MINUTES)
        }
        self.sessions[session_id] = session_data
        resp = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
        resp.set_cookie(key="sessionid", value=session_id)
        return resp

    def get_current_user(self, request: Request):
        sid = request.cookies.get("sessionid")
        if sid and sid in self.sessions:
            data = self.sessions[sid]
            if datetime.now() < data["expires_at"]:
                return data
            else:
                del self.sessions[sid]
        return None

    async def logout_user(self, request: Request):
        sid = request.cookies.get("sessionid")
        if sid and sid in self.sessions:
            del self.sessions[sid]
        resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
        resp.delete_cookie(key="sessionid")
        return resp

authhandler = AuthHandler()

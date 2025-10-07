from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from auth import authhandler
from energy import router as energy_router, seed_energy_topology

app = FastAPI(title="Secure Login Portal")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

@app.on_event("startup")
def startup_seed():
    seed_energy_topology()

app.include_router(energy_router)

@app.get("/", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
async def login(request: Request, email: str = Form(...), password: str = Form(...)):
    return await authhandler.login_user(request, email, password)

@app.post("/register")
async def register(request: Request, username: str = Form(...), email: str = Form(...), password: str = Form(...)):
    return await authhandler.register_user(request, username, email, password)

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request):
    user = authhandler.get_current_user(request)
    if not user:
        return RedirectResponse(url="/", status_code=303)
    from energy import energy_dashboard
    return await energy_dashboard(request)

@app.post("/logout")
async def logout(request: Request):
    return await authhandler.logout_user(request)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

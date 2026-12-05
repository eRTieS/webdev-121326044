from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.routes.admin import api_router as admin_api_router
from src.routes.admin import page_router as admin_page_router
from src.routes.auth import router as auth_router
from src.routes.events import router as events_router
from src.routes.google import router as google_router
from src.routes.notifications import announcements_router
from src.routes.notifications import router as notifications_router
from src.routes.rooms import router as rooms_router

load_dotenv()

app = FastAPI(title="Lab Booking System")

app.include_router(auth_router)
app.include_router(events_router)
app.include_router(rooms_router)
app.include_router(google_router)
app.include_router(notifications_router)
app.include_router(announcements_router)
app.include_router(admin_api_router)
app.include_router(admin_page_router)

static_dir = Path(__file__).parent / "static"
static_dir.mkdir(parents=True, exist_ok=True)

app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/")
def index():
    index_file = static_dir / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"message": "Lab Booking System API"}
